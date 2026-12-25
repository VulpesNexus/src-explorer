"""
srcsdk.tools.trackexport — project one track into an asset bundle.

    python -m srcsdk.tools.trackexport <track.psw> <outdir>

**One command, one directory, everything the SDK knows about that track.** The
point is that Blender imports *a track*, not five formats: the addon reads a
GLB and a JSON and never learns what a `.psw`, `.pss`, `.bgd` or `.bcd` is.

    APTL.srcasset/
      geometry.glb    meshes, materials, UVs, vertex color, embedded PNGs
      asset.json      kind, cameras, trigger groups, traffic lights, lanes,
                      nodes, the start grid, and what could not be read

The container itself is `model.bundle`'s — its suffix, its manifest name and
the fields every document must carry. This module supplies the *track's*
payload and nothing about the packaging, which is what makes a second asset
kind a projection rather than a second exporter.

Everything here is already proven elsewhere; this module only assembles it.
The geometry and material join is `knowledge.resolve.textured_world_scene`,
the images are `pss.images()`, the gameplay records are `bgd.typed_records()`,
and the cameras are `bcd`'s unit quaternions.

**What is deliberately absent is reported, not omitted.** `asset.json` carries
an `unavailable` map naming every subsystem the SDK cannot supply and why, so
an importer shows a track with three missing subsystems rather than a track
that silently has none.

Stdlib-only apart from the SDK.
"""
import collections
import json
import math
import os
import struct
import sys

from ..bin.binio import BinaryError
from ..codecs import base as codec_base
from ..core import buildid
from ..model import bundle as bundle_mod, gamemode
from ..model import assetlog
from ..model import textureedit
from ..model import collision as collision_mod, mesh as mesh_mod
from ..model import gen2track
from ..model import ps2mesh
from ..model import trackresource


#: The manifest's word for baked light the console multiplies into the picture
#: as both are stored (`blender.scenebuild._light_as_the_game`). A Burnout 3 or
#: later track does not say it: the game brightens those afterward, by fog,
#: a full-screen pass, and bloom, and the linear product stands in for that.
LIGHT_AS_STORED = "stored values"


def _see_through(scene):
    """What a manifest adds for a track of which no mesh says in which pass of
    the world it is drawn (`DrawState.render_pass`): Burnout 1, and the DS.

    The 3D view draws what is see-through there from the farthest to the
    nearest, and the add-on lets Blender do the same
    (`blender.scenebuild._draw_by_distance`).
    """
    if any(getattr(mesh.draw_state, "render_pass", None) is not None
           for mesh in scene.meshes):
        return {}
    return {"see_through": "by distance"}


def _read(path):
    """The asset's bytes — `core.openable`, never builtin `open`.

    `path` may be a disc locator (`image!/INTERNAL/PATH`). See RC12 B-1:
    three enabled Blender verbs, three `FileNotFoundError`s, one builtin
    `open` apiece.
    """
    from ..core import openable
    return openable.read_bytes(path)



#: How far above a world file to look for its logical siblings.
_SEARCH_DEPTH = 4
_DIR_CACHE = {}


def _folder_of(path):
    """The folder of a file, or of a member of a disc image."""
    if "!" in str(path):
        return str(path).replace("\\", "/").rsplit("/", 1)[0] + "/"
    return os.path.dirname(os.path.abspath(path))


def _sibling_files(psw_path, stem, ext):
    """Every `<stem>*<ext>` belonging to this track, wherever the build put it.

    **A track's files are not always in one directory.** PS2 and GameCube keep
    the whole track together; **Xbox scatters it** — `.psw` under
    `tracks0/forward/aptl/`, `.bgd` and `.bcd` under `tracks/forward/aptl/`,
    `.pss` under `trackpss/forward/`. Listing the world file's own folder found
    nothing there, and the bundle exported an Xbox track with zero cameras,
    zero lanes and zero triggers while reporting no error — indistinguishable
    from a track that has none.

    The local directory is tried first. Distant companions require a positive
    build or explicit Xbox layout boundary, shared with the static-world
    lookup. An unknown standalone output stays local: limiting ancestor count
    alone still recursively searches shared temporary trees and other builds.
    """
    from ..core import openable, title, xboxtracklayout

    def mine(rows):
        return [full for name, full in sorted(rows)
                if name.lower().startswith(stem.lower())
                and name.lower().endswith(ext)]

    # Through `openable`, so a member of a disc image lists its own folder; and
    # the retail Xbox layout is a rule about names, asked before any walk.
    here = mine(openable.directory_files(_folder_of(psw_path))) \
        or mine(xboxtracklayout.companions(psw_path))
    if here or "!" in str(psw_path):
        return here
    folder = os.path.dirname(os.path.abspath(psw_path))
    found = []
    boundary = title.companion_search_root(psw_path)
    if not boundary:
        return []
    key = (folder, stem.lower(), ext, boundary)
    if key in _DIR_CACHE:
        return _DIR_CACHE[key]
    for up in title.companion_search_folders(psw_path, boundary, _SEARCH_DEPTH):
        for root, _dirs, files in title.walk_companion_tree(up, boundary):
            hits = [os.path.join(root, f) for f in sorted(files)
                    if f.lower().startswith(stem.lower())
                    and f.lower().endswith(ext)]
            if hits:
                found = hits
                break
        if found:
            break
    _DIR_CACHE[key] = found
    return found


def _cameras(psw_path, stem):
    """`(sets, unavailable)` — replay camera sets, one per game-mode layer.

    The layer number **is** a game mode, not an index: `CReplayCameraData::
    Setup` switches nine modes onto four layers, so the names are the modes.

    Returns the refusals alongside the sets so the caller can fold them into
    the manifest's `unavailable` map. Returning only the sets is what allowed a
    camera set to vanish from a bundle without a word.
    """
    from ..codecs import bcd
    names = {0: "race", 1: "twoplayer", 2: "crash", 3: "drivinglesson"}
    out, missing = [], {}
    codec = bcd.BcdCodec()
    for path in _sibling_files(psw_path, stem, ".bcd"):
        entry = os.path.basename(path)
        low = entry.lower()
        if not low.startswith(stem.lower() + "_"):
            continue
        try:
            layer = int(os.path.splitext(low)[0].rsplit("_", 1)[1])
        except (ValueError, IndexError):
            continue
        # A `.bcd` that will not read is *recorded*, never dropped. The `.bgd`
        # loop in `logical_document` has always written `unavailable["bgd:" +
        # entry]`; this loop silently produced a bundle with fewer camera sets
        # than the track has, and nothing in the manifest said so. A bundle
        # that omits data without declaring the omission is the one failure the
        # `unavailable` contract exists to prevent.
        got = codec_base.attempt(codec, "parse", _read(path),
                                 codec_base.Context(source=path))
        if got.failed:
            missing["bcd:" + entry] = got.sentence()[:120]
            continue
        model = got.value
        records = []
        for rec in getattr(model, "records", []) or []:
            records.append({
                "quaternion": [round(float(v), 6) for v in rec.quaternion],
                "position": [round(float(v), 4) for v in rec.position],
            })
        out.append({"layer": layer, "mode": names.get(layer, "layer%d" % layer),
                    "file": entry, "cameras": records})
    return out, missing



#: `%1x` in `%s%s%1x_%02x.bgd` is `EGameModeUniqueTypes + 1`, read out of
#: `CGameData::Setup` (Aug 5 prototype, 0x0022B750). So layer 1 is mode 0,
#: layer 5 is mode 4, and so on.
#:
#: The enumerator names *are* recoverable, and are now recovered --
#: `model.gamemode` holds them and `bin.dwarf1.element_list` reads them out of
#: any build carrying `.debug`. Layer 1 is `eGAMEMODE_NORMAL`, the race track,
#: which is what "the track" means to someone opening one.
DEFAULT_LAYER = gamemode.DEFAULT_LAYER


def _layer_of(entry):
    """The `%1x` digit of a `<track><layer>_<zone>.bgd`, or None."""
    stem = os.path.splitext(entry)[0]
    if "_" not in stem:
        return None
    head = stem.rsplit("_", 1)[0]
    return int(head[-1]) if head and head[-1].isdigit() else None


def layers_present(psw_path):
    """The gameplay-layer digits this world's `.bgd` siblings hold. `set`.

    The public door to `_sibling_files` + `_layer_of`, which the Explorer's
    `tasks_blender.track_layers` reached directly (2026-10-23:
    `test_zz_guard.TheShellNamesNoPrivateSdkSymbol` named
    `trackexport._sibling_files` and `trackexport._layer_of` at
    `adapter/tasks_blender.py:554` and `:557`). Same lookup, same answer:
    every `<stem>*.bgd` wherever this build keeps them, and the `%1x` digit
    of each; a name without one is left out. Raises `OSError` as the
    directory listing does.
    """
    stem = os.path.splitext(os.path.basename(psw_path))[0]
    found = (_layer_of(os.path.basename(p))
             for p in _sibling_files(psw_path, stem, ".bgd"))
    return {digit for digit in found if digit is not None}


def _nodes(track):
    blk = track.block("nodes")
    if not blk:
        return []
    out = []
    for i in range(blk.count):
        o = blk.offset + i * blk.stride
        if o + 16 > len(track.blob):
            break
        x, y, z, _w = struct.unpack_from(track.endian + "4f", track.blob, o)
        out.append((x, y, z))
    return out


def _segment_node_starts(track, lane_block):
    """Each lane's first segment-node pair, from `LaneData.mpaSegmentNodeData`.

    **Read from the record, and checked against the law.** The member is at +8
    and holds an element index; the fence-post law says it must equal the
    running total of `nseg + 1`. Where the file agrees the file wins, and where
    a record is unreadable the law supplies the value — so a truncated or
    older file still lays out rather than raising.
    """
    import struct as _struct

    starts, running = [], 0
    for i in range(lane_block.count):
        o = lane_block.offset + i * lane_block.stride
        stated = None
        if o + 12 <= len(track.blob):
            nseg, = _struct.unpack_from(track.endian + "i", track.blob, o)
            stated, = _struct.unpack_from(track.endian + "I", track.blob, o + 8)
        else:
            nseg = 0
        starts.append(stated if stated is not None else running)
        running += (nseg or 0) + 1
    return starts


def _lanes(track, nodes, prefix):
    """One polyline per lane, from its own slice of the segment array.

    **Lanes partition the segment array** — `sum(mnNumSegments)` equals the
    segment row count on 3,309 of 3,321 networks across 1,107 files — so a
    lane's segments are a contiguous run and its polyline is those segments'
    nodes in order.

    A `SegmentNodeData` names **two** nodes, and the measured evidence is that
    they are the lane's left and right edge rather than a span: `mrWidth`
    tracks the distance between them. So the center line emitted here is their
    midpoint, and both edges are kept so nothing is invented or lost.
    """
    from ..codecs import bgd
    lane_block = track.block(prefix + ".lanes")
    seg_block = track.block(prefix + ".segment_nodes")
    if not lane_block or not seg_block:
        return []
    pairs = []
    for i in range(seg_block.count):
        o = seg_block.offset + i * seg_block.stride
        if o + 4 > len(track.blob):
            break
        pairs.append(struct.unpack_from(track.endian + "2H", track.blob, o))
    # **The file states where each lane's pairs begin, and it is not a running
    # total of `num_segments`.** `LaneData.mpaSegmentNodeData` holds an element
    # index, rebased at load, and a lane owns `nseg + 1` pairs — fence posts,
    # one per segment boundary. Exact on 218,555 of 218,555 lanes.
    #
    # Accumulating `num_segments` instead drifts by +1 per lane, so lane 0
    # decoded correctly and every later lane borrowed its neighbor's nodes --
    # which is the "teleport across the map" that `_split_at_discontinuities`
    # was drawing around on 61% of a track's lanes.
    starts = _segment_node_starts(track, lane_block)
    out = []
    for index, lane in enumerate(bgd.typed_records(track, lane_block)):
        n = lane.get("num_segments", 0) or 0
        start = starts[index]
        centre, left, right = [], [], []
        for a, b in pairs[start:start + n + 1]:
            if a >= len(nodes) or b >= len(nodes):
                continue
            pa, pb = nodes[a], nodes[b]
            left.append([round(v, 4) for v in pa])
            right.append([round(v, 4) for v in pb])
            centre.append([round((pa[k] + pb[k]) / 2.0, 4) for k in range(3)])
        runs = _split_at_discontinuities(centre)
        out.append({
            "index": lane["index"],
            "lane_type": lane.get("lane_type"),
            "looped": bool(lane.get("looped")),
            "num_sectors": lane.get("num_sectors"),
            "num_segments": n,
            "centre": centre, "left": left, "right": right,
            # Index of each point that begins a new run. Empty for a lane
            # whose points are one continuous path.
            "breaks": _break_indices(centre),
            "runs": runs,
        })
    return out


#: A lane's segments sit ~6 units apart. A step this much larger than the
#: lane's own median is not a lane going somewhere — it is two pieces of lane
#: with nothing measured between them.
#:
#: Relative, not absolute: a lane's spacing is a property of the track it is
#: on, and a fixed threshold would classify a sparse lane as broken.
_BREAK_RATIO = 25.0


def _break_indices(points):
    """Indices where consecutive points are implausibly far apart."""
    if len(points) < 3:
        return []
    steps = [_dist(a, b) for a, b in zip(points, points[1:])]
    ordered = sorted(steps)
    median = ordered[len(ordered) // 2] or 0.0
    if median <= 0.0:
        return []
    return [i + 1 for i, step in enumerate(steps)
            if step > median * _BREAK_RATIO]


def _dist(a, b):
    return math.sqrt(sum((a[k] - b[k]) ** 2 for k in range(3)))


def _split_at_discontinuities(points):
    """Split a lane's center line into runs of genuinely adjacent points.

    **A polyline asserts that its points are connected, and for 61% of this
    track's lanes that assertion is false.** Each affected lane runs correctly
    at ~6-unit spacing, teleports once across the map, then continues correctly
    -- two contiguous pieces concatenated into one curve, which Blender then
    draws as a spike through the middle of the track. That spike is what a user
    sees and selects; the geometry itself is clean (`geometry.glb`'s largest
    mesh is 6x the median extent, i.e. ordinary).

    **The cause was fixed on 2026-08-11 and this is now a dormant guard.**
    Lane membership was reconstructed by accumulating `mnNumSegments`, which
    drifts by +1 per lane because a lane owns `nseg + 1` segment-node pairs;
    `_segment_node_starts` reads the file's own `mpaSegmentNodeData` instead.

    Measured after the fix over the whole Burnout 1 + Burnout 2 corpus --
    **2,599 files, 218,555 lanes, 0 discontinuous** — against 39 of 64 on
    `APTL` before it. The 61% figure above is history.

    **It is kept rather than deleted**, because "the drift was the only cause"
    is an inference and deleting the guard would replace one inference with
    another: a lane in a file this corpus does not hold could still be
    genuinely discontinuous, and drawing a line through a gap nothing measured
    is the failure this function exists to prevent. It fires zero times today
    and stays as the thing that would notice.

    T119 solved, applied by T354.
    """
    breaks = _break_indices(points)
    if not breaks:
        return [points] if points else []
    runs, previous = [], 0
    for cut in breaks:
        runs.append(points[previous:cut])
        previous = cut
    runs.append(points[previous:])
    return [r for r in runs if len(r) >= 2]


# ---------------------------------------------------------------------------
# Generation 0's logical half
# ---------------------------------------------------------------------------
#: `<track>RPC.SGD` is not a gameplay layer. The Burnout 1 loader formats two
#: templates and the second names this file on its own — `%s%s\%srpc.sgd` at
#: 0x0021d85c in `SLES_504.45`, beside `%s%s\%s%1d.sgd` at 0x0021d810 — so a
#: reel is a different document that happens to share the extension.
_CAMERA_REEL = "rpc"


def _is_camera_reel(path):
    return os.path.splitext(os.path.basename(path))[0].lower().endswith(
        _CAMERA_REEL)


def _legacy_layer_of(entry, stem):
    """The trailing digit of a `<stem><digit>.sgd`, or None.

    **A digit, not a game mode.** The Burnout 1 executable formats
    `%s%s\\%s%1d.sgd`, so the loader itself treats this as one decimal
    parameter — and that is the whole of what is established. Burnout 2's
    identical-looking `%1x` *is* `EGameModeUniqueTypes + 1`, recovered from
    `CGameData::Setup`; nothing has read the Generation 0 caller, and
    promoting the later fact onto the earlier file would be a claim no
    measurement supports. The nine layers of one Burnout 1 track are not
    interchangeable — `EU21`..`EU29` fall into six distinct SHA-256s — so
    which one a bundle carries matters and is reported rather than named.
    """
    name = os.path.splitext(os.path.basename(entry))[0]
    if not name.lower().startswith(stem.lower()):
        return None
    tail = name[len(stem):]
    return int(tail) if tail.isdigit() and len(tail) == 1 else None


#: How many decimals a coordinate keeps in the bundle. **The same rounding on
#: both sides or nothing.** `trackimport` re-projects through this module and
#: compares, so a value rounded here and not there reports every record on the
#: track as edited — which is the whole reason `logical_document` exists as
#: one function rather than two copies.
_PLACES = 4


def _alias_unbound_materials(scene, images, declared_alpha):
    """Give every `unbound:<texture>` material the picture it names.

    **A stated refusal is not a reason to draw nothing.** `psw.scene()` names a
    mesh the PVS does not select `unbound:APT_Plane_Wnds` — the prefix says
    *the streamed material table does not reach this surface*, which is true
    and worth keeping. But `images` is keyed by the engine's texture name, so
    the prefixed material matched no track, `glb_bytes` wrote it with no
    `baseColorTexture`, and the airplane in APTL imported with a blank
    fuselage. The user reported it as missing windows, which is exactly what
    it was.

    The identity is not in doubt and that is what licenses this. Over the five
    retail PS2 builds `material_residue()` measures **640 meshes of 426,596**,
    every one with an `mpNiceUsefulPointer` resolving to a real `PSSMaterial`,
    and on the 425,956 meshes where the PVS route and the pointer route can
    both speak they agree **425,956 to 0**. Forward and reverse worlds are
    independent witnesses — different files, different material arrays,
    different indices (APTL forward 73/74, reverse 82) — and name the *same*
    textures. What the residue lacks is a PVS *selection*, not an identity.

    So the alias is added and **`mesh_materials()` is untouched**: that
    dictionary still means "what the PVS selects", the material keeps its
    prefixed name, and only the image follows. Widening `mesh_materials()`
    would make the engine's own table say something it does not; giving a
    named surface its texture does not.

    `declared_alpha` is aliased with it, or the windows would export under the
    histogram inference instead of the register the `.pss` declares — the
    41.38% disagreement `static_world_declared_alpha` measures.
    """
    from ..codecs import psw as psw_mod
    from ..model import export as export_mod

    added = 0
    for name in export_mod.material_names(scene) or ():
        if not name.startswith(psw_mod.UNBOUND_PREFIX):
            continue
        bare = name[len(psw_mod.UNBOUND_PREFIX):]
        if bare in images and name not in images:
            images[name] = images[bare]
            added += 1
        if declared_alpha and bare in declared_alpha:
            declared_alpha.setdefault(name, declared_alpha[bare])
    return added


def _round_rows(rows, names=None):
    """Round every coordinate in a record list, and attach designer names.

    `names` is the run `knowledge.resolve.legacy_names` joined to this block,
    positionally. A row past the end of the run simply gets none: the join
    already refused anything it could not close exactly, so a short run here
    would be a `.sid` naming fewer records than the block holds, which is what
    a subset-naming symbol table does.
    """
    out = []
    for i, row in enumerate(rows):
        clean = {}
        for key, value in row.items():
            if isinstance(value, tuple):
                clean[key] = [round(float(v), _PLACES) for v in value]
            elif isinstance(value, list) and value and isinstance(value[0],
                                                                  tuple):
                clean[key] = [[round(float(v), _PLACES) for v in item]
                              for item in value]
            elif isinstance(value, float):
                clean[key] = round(value, _PLACES)
            else:
                clean[key] = value
        if names and i < len(names):
            clean["name"] = names[i]
        out.append(clean)
    return out


def _static_world_model(psw_path, stem):
    """The parsed sibling `.pss`, or None — never raising.

    **A refused companion is a report, never an abort**, for the fourth time
    in this module. Generation 0's static world declares `0xF00D` and the
    codec declines it; a Generation 2/3 track has no `.pss` at all; an Xbox
    disc keeps it in a different directory, which is why the location question
    goes to `knowledge.resolve` and not to `os.path.dirname`. Any of those
    means no prop rows, and none of them may cost the track its node graph.

    **Only the file's own refusals are caught.** The first draft of this used a
    bare `except Exception` and swallowed a `NameError` — `resolve_mod` is
    imported inside `build()` and not at module scope — so every track
    reported zero props and looked exactly like a corpus that places none.
    `BinaryError` and `OSError` are facts about the file and the disc;
    everything else is a fact about the SDK and must reach the caller, which is
    `codecs.base.attempt`'s rule applied one layer up.
    """
    from ..codecs import pss as pss_codec_mod
    from ..knowledge import resolve as resolve_mod
    static_path = resolve_mod._static_world_for(psw_path, stem)
    if not static_path:
        return None
    try:
        return pss_codec_mod.PssCodec().parse(
            _read(static_path), codec_base.Context(source=static_path))
    except (BinaryError, OSError):
        return None


def _streamed_world_model(psw_path, world=None):
    """The parsed `.psw` itself, or None — never raising.

    **`world` is an already-parsed model, and passing it matters.** `build()`
    parses the world at its top and then calls `logical_document`, so parsing
    again here would read every world twice — and Generation 0's `USAM.PSW` is
    **89.4 MB**, walked chunk by chunk down a spool chain. The extra parse also
    bought nothing there: Burnout 1 declares no corona arrays, so the second
    read was pure cost on exactly the largest files in the corpus.

    The sibling of `_static_world_model`, and it catches the same two
    exception types for the same reason: a `BinaryError` or an `OSError` is a
    fact about the file and must cost the track only its coronas, while
    anything else is a fact about the SDK and has to reach
    `codecs.base.attempt`.

    With nothing handed over it parses independently of the visual pipeline,
    which is right for `model.trackedit` and `tools.trackinventory`: they call
    `logical_document` on its own and legitimately have no world to give.
    """
    if world is not None:
        return world
    try:
        return codec_base.get_codec("psw").parse(
            _read(psw_path), codec_base.Context(source=psw_path))
    except (BinaryError, OSError):
        return None


def _prop_rows(static):
    """`logical["props"]` — one row per placed prop in the static world.

    **Six fields, and `PROJECTION` classifies every one**, because the record
    is 64 bytes with eight declared members and all eight are here: the four
    vectors are the `transform`, the two identity words and the hull are the
    address, and the flags word and the collision intensity are carried
    read-only. Nothing about `B2PropObject` is left for the ledger to guess at.

    `index` is a bundle-local handle — the row's position in this list, which
    is what `_walk_records` and `blender.sceneread` join on. It is *not* the
    identity: `(type, hull, slot)` is, it is stated by the record itself, and
    it is what `trackimport` matches a row back to a file offset with. A list
    position would change the moment a prop type placed one more copy.

    The transform is rounded to the display quantum like every other row here,
    which is what keeps the identity property true — `trackimport` compares
    the bundle against this same projection, so both sides carry the same
    rounding and an untouched prop produces no change.
    """
    out = []
    for i, placement in enumerate(getattr(static, "prop_matrices", None) or ()):
        out.append({
            "index": i,
            "type": placement.index,
            "hull": placement.hull,
            "slot": placement.slot,
            "transform": [round(float(v), _PLACES)
                          for v in placement.transform],
            "collision_world_intensity": round(float(placement.intensity), 6),
            # A hex string rather than an integer: it is a bit field, it is
            # the same value on every corpus placement, and 131075 in a JSON
            # document tells a reader nothing about which bits are set.
            "matrix_flags": "0x%08X" % placement.flags,
        })
    return out


#: How a non-finite float leaves this module. **JSON has no literal for one**,
#: and `json.dump`'s default `allow_nan=True` writes a bare `Infinity`, which
#: Python reads back and RFC 8259 does not permit -- so a bundle carrying it
#: is unreadable by any strict parser a modder might point at it.
#:
#: This is not hypothetical and not rare: `B2CoronaTag.mrFlashFrequency` is
#: `+inf` (`0x7F800000`, one bit pattern, never any other) on **82,920 of
#: 92,860** PS2 corona tags. A token keeps the value exact and the document
#: portable, and `_float_in` is its only inverse.
#:
#: **It is not a sentinel and must not be rendered as one.** The obvious
#: reading — that `+inf` means "does not flash" and pairs with
#: `mnFlashType == 0` — is **refuted**: over 167,148 tags, flash type 0
#: splits 82,900 infinite against 66,328 finite, and flash type 1 carries 20
#: infinite. So it is carried as a value whose meaning is unmeasured, exactly
#: like `u1`, rather than translated into a flag nobody has evidence for.
_NON_FINITE = {float("inf"): "+inf", float("-inf"): "-inf"}


def _float_out(value, places):
    """A float as JSON: a rounded number, or an exact token if non-finite."""
    value = float(value)
    if value != value:                       # NaN, which is not == to itself
        return "nan"
    token = _NON_FINITE.get(value)
    return token if token is not None else round(value, places)


def _float_in(value):
    """The inverse of `_float_out`, for a reader turning a row back."""
    if isinstance(value, str):
        if value == "nan":
            return float("nan")
        return float(value.replace("+", ""))
    return float(value)


def _instance_rows(world, counts):
    """`logical["instances"]` — one row per placed copy of a `.pss` object.

    **The geometry already travels; this is what makes it diffable.** An
    instanced building reaches `geometry.glb` as a placed mesh, and
    `model.trackedit` compares *fields*, not meshes — so without these rows a
    building moved in Blender would change the GLB, change nothing the diff
    could see, and be reported as a clean round trip. That is the same hole
    `_prop_rows` was written to close for the static world's props.

    **Identity is `(kind, unit, slot, index)` and the file states all four.**
    `kind` is which of `mpInstanced`/`mpLitInstanced` declared it, `slot` is
    which `.pss` object it places, and `index` is the copy's position inside
    that slot's `mnNumLTMs` run — a slot places its object many times, so the
    first three name a run rather than a matrix. On `APTL` the four are
    distinct across all 882 placements and so is `offset`.

    `colour` is present only on an `instance`: a lit placement is a stock
    `RwMatrixTag` with a pad word where the Criterion record keeps its RGBA,
    so emitting a color there would be inventing one out of padding.
    """
    from ..codecs.psw import require_authorable
    require_authorable(world, '_instance_rows')
    out = []
    if not counts:
        return out
    for row_index, p in enumerate(world.instance_placements(counts)):
        row = {
            "kind": p.kind,
            "unit": p.unit,
            "slot": p.slot,
            # **`index` is the BUNDLE ROW and `copy` is the record's own
            # number**, and getting that round the wrong way cost 20 rows on
            # the first run. `blender.sceneread._by_index` keys every record
            # list on `row["index"]`, so putting the per-slot copy number
            # there collided every slot's copy 0 into one dictionary entry --
            # the identical mistake `_prop_rows` records, where 90 of a
            # track's 91 placements claimed row 0.
            "index": row_index,
            "copy": p.index,
            "offset": p.offset,
            "transform": [round(float(v), _PLACES) for v in p.transform],
        }
        if p.colour is not None:
            row["colour"] = [int(v) for v in p.colour]
        out.append(row)
    return out


def _corona_rows(world):
    """`logical["coronas"]` — one row per `B2CoronaTag` the world places.

    A corona is a **placement, not geometry**: the engine draws a
    camera-facing sprite of `CORONA_TYPES[type]` at `pos`, and there is no
    mesh anywhere behind the record. So these rows are the whole of its
    representation, exactly as `_prop_rows` is for a prop's transform — and
    unlike a prop, nothing rides in `geometry.glb` alongside them.

    **Identity is `(unit, type, index)` and it is stated by the file**, not by
    this list's ordering: `type` is the `EInGameCoronaType` whose
    `mnNumCoronas[k]`/`mpCoronas[k]` pair the tag was reached through, and
    `index` is its position inside that one array. A bundle-local `index`
    would change the moment any earlier array grew. `offset` is carried as
    well because a return path splices at it, and because it is the only field
    that lets a reader check this row against a hex dump.

    `u1` is a hex string for the same reason `matrix_flags` is: it is four
    bytes of an anonymous union nobody has interpreted (`codecs.psw`'s
    `CORONA_FIELDS` records the two refuted readings), and rendering it as a
    float in a document a person edits would invite an edit to a field whose
    meaning is unmeasured. It round-trips byte-exact and is classified
    `uninterpreted`, never `unknown`.

    Positions are rounded to the display quantum like every other row here,
    which is what keeps the identity property true.
    """
    from ..codecs.psw import require_authorable
    require_authorable(world, '_corona_rows')
    out = []
    for tag in (world.corona_tags() if callable(
            getattr(world, "corona_tags", None)) else ()):
        out.append({
            "unit": tag.unit,
            "type": tag.type,
            "type_name": tag.type_name,
            "index": tag.index,
            "offset": tag.offset,
            "position": [round(float(v), _PLACES) for v in tag.pos],
            "view_distance": _float_out(tag.view_distance, 4),
            "size_x": _float_out(tag.size_x, 4),
            # 0..128, the GS convention — not a byte scale. Stated here
            # because a reader seeing 128.0 will otherwise assume 0..255 and
            # halve every color on the way back.
            "colour": [_float_out(tag.red, 4), _float_out(tag.green, 4),
                        _float_out(tag.blue, 4)],
            "flash_frequency": _float_out(tag.flash_frequency, 6),
            "flash_phase": _float_out(tag.flash_phase, 6),
            "flash_type": tag.flash_type,
            "u1": "0x" + tag.u1.hex().upper(),
        })
    return out


#: The four traffic-tail categories, and the short phrase each is called by in
#: a report. **Not a description** — what a hull or a corner *is* belongs in
#: `TRACK_LOGICAL_LAYERS.md` and in `trackedit.PROJECTION`'s per-field notes,
#: and the first version of this table put all four descriptions into one loss
#: ledger entry, which the Explorer then rendered as a forty-line paragraph
#: above the thing the user actually needed. A dialog row states the *limit*;
#: the manual states the concept.
#:
#: **They are editable, and the first version of this table said otherwise.**
#: It classified all four read-only on the reasoning that "every field is a
#: count or an index into another array". Half of that is true and the
#: conclusion did not follow: an *index* names an existing record in another
#: array, so rewriting it merely re-points and is an ordinary substitution --
#: measured, `bgd.write_record` places a corner's radius in two bytes inside
#: that corner's own record and touches nothing else. Only the two per-hull
#: **counts** are structural, because a hull's run is contiguous and changing
#: its length renumbers every run after it.
TRAFFIC_TAIL_CATEGORIES = (
    ("traffic_hulls", "traffic hulls"),
    ("traffic_generators", "traffic generators"),
    ("traffic_fillers", "traffic fillers"),
    ("corners", "corners"),
)


def _traffic_tail(track, logical, unavailable):
    """Project traffic hulls, generators, fillers and corners.

    Identity is preserved as the file states it: a hull carries the `(first,
    count)` of each run it owns, computed by `bgd.hull_runs` from the record's
    own pointer, and every generator and filler carries the index of the hull
    that owns it. Nothing here is derived from proximity or from a threshold.

    A hull whose run pointer is the null sentinel reports `first: None`, and
    the owner back-reference is simply absent for anything no hull claims --
    which would be a finding, not something to paper over, so
    `traffic_tail_unowned` states the count rather than leaving it silent.
    """
    from ..codecs import bgd
    hull_block = track.block("traffic_hulls")
    present = []
    for name, label in TRAFFIC_TAIL_CATEGORIES:
        block = track.block(name)
        rows = (_round_rows(bgd.typed_records(track, block))
                if block is not None else [])
        logical[name] = rows
        if rows:
            present.append(label)
        else:
            # **Absence is per category and gets its own row.** A track with
            # no corners and 300 generators is not the same asset as one with
            # neither, and `bundle.subsystems` cannot tell them apart from a
            # zero count alone.
            unavailable[name] = bundle_mod.unavailable_entry(
                "This track declares no %s." % name.replace("_", " "),
                bundle_mod.EMPTY)
    if present:
        # **One short row, not four long ones.** `bundle.SUBSYSTEMS` already
        # prints the counts, so four entries repeating those names would be one
        # fact wearing two rows — the defect `subsystems()` exists to prevent.
        # What the counts cannot say is where the limit falls, and that is all
        # this says. Under a key no subsystem is named after, so it survives
        # `subsystems()`; same shape as `resident world`.
        unavailable["traffic tail"] = bundle_mod.unavailable_entry(
            "%s are in the bundle and go back. %s"
            % (_and(present), _GROWTH_LIMIT), bundle_mod.EXPORTED)
    if hull_block is None:
        return
    owned = {"traffic_generators": {}, "traffic_fillers": {}}
    for hull in logical.get("traffic_hulls") or ():
        runs = bgd.hull_runs(track, hull_block, hull["index"])
        hull["runs"] = {}
        for array, (first, count) in runs.items():
            hull["runs"][array] = {"first": first, "count": count}
            if first is None:
                continue
            for j in range(first, first + count):
                owned[array][j] = hull["index"]
    unowned = 0
    for array, by_index in owned.items():
        for row in logical.get(array) or ():
            holder = by_index.get(row["index"])
            if holder is None:
                unowned += 1
            else:
                row["hull"] = holder
    logical["traffic_tail_unowned"] = unowned


#: The one limit all four share, stated once so the four entries cannot drift
#: apart. It is a limit on *growth*, not on fidelity: every value goes out and
#: comes back identical, and a scalar edit is written in place.
_GROWTH_LIMIT = (
    "Values are edited in place and round-trip byte-identically. What is "
    "refused is growth: a hull's two run lengths, and adding or removing any "
    "record, because every block's length is declared in the header and every "
    "later offset derives from it.")


def _and(items):
    """`a, b and c` — rendered as prose, so it reads as prose."""
    items = list(items)
    if len(items) < 2:
        return "".join(items)
    return "%s and %s" % (", ".join(items[:-1]), items[-1])


def _trigger_semantics(track, logical):
    """Attach the lap table to each trigger group and targets to each trigger.

    Both come from `codecs.bgd`, which recovered them from the engine rather
    than from a distribution: `mapTriggers` is indexed by the car's lap and
    `mnNumTriggers` bounds the loader's fixup, so a slot at or beyond it is
    unreachable however plausible its contents look. Unreachable slots are
    carried with `reachable: false` rather than dropped — 1,080 of them hold
    a non-sentinel word in the retail corpus, and a reader that cannot see
    them cannot tell dead authoring residue from a shorter array.
    """
    from ..codecs import bgd
    group_block = track.block("trigger_groups")
    trigger_block = track.block("triggers")
    if group_block is not None:
        for group in logical.get("trigger_groups") or ():
            slots = bgd.trigger_lap_slots(track, group_block, group["index"])
            group["lap_slots"] = slots
            group["laps_reachable"] = sum(1 for s in slots if s["reachable"])
    if trigger_block is None:
        return
    rows = _round_rows(bgd.typed_records(track, trigger_block))
    for row in rows:
        row["targets"] = bgd.trigger_targets(track, trigger_block,
                                             row["index"])
    logical["triggers"] = rows
    # Which triggers any group can actually reach, using the fixup bound. A
    # trigger outside this set is in the file and unreachable — 1,506 of the
    # corpus's 4,539 are, and they are concentrated in the low-lap variants of
    # a track whose trigger set was authored for the five-lap event.
    reached = set()
    for group in logical.get("trigger_groups") or ():
        for slot in group.get("lap_slots") or ():
            if slot["reachable"] and slot["trigger"] is not None:
                reached.add(slot["trigger"])
    for row in rows:
        row["reachable"] = row["index"] in reached


def _legacy(paths, layer, logical, unavailable):
    """Project a Burnout 1 `.sgd` (and its `.sid`) into the bundle's own keys.

    **The keys are Generation 1's wherever the meaning is the same**, so the
    Blender add-on draws a Burnout 1 node graph with the code that draws a
    Burnout 2 one and nothing had to learn a second vocabulary — the same
    argument `_gen2_gameplay` makes one generation later.

    What is exported is exactly what the file states:

    * **the node graph** — `NodePos`, `count[1]` of them, three floats each;
    * **the splines** — `SplineData` states `mNumPoints` and the index of its
      first node, and those ranges **tile the node array exactly** on 1,377 of
      1,377 corpus files, so a spline's polyline is its own nodes in order
      with no proximity test and no threshold. A file that does not tile gets
      no lanes and says so;
    * **the start grid** — `TrackData.mStartPos` / `mStartDir`, four slots;
    * **the names**, where a `.sid` sits beside the file.

    * **the triggers, traffic generators, hotspots and traffic lights** --
      added by **T334** and typed from the build's own DWARF-1. This paragraph
      used to say they were *"deliberately **not** exported … none of their
      record layouts is typed, so their positions are unknown"*, which was
      true of the **stride table** and stopped one query short: all four types
      are declared with member names and byte offsets. Kept because the shape
      of the claim is the useful part.

    **All of it goes back into the game as of 2026-08-11**, through
    `codecs.sgd.write_record`. The two exceptions are not the writer's: a
    hotspot's and a light's lane slots are filtered to the live ones here, so
    the list index is not the record's slot index, and a traffic generator
    rides in `gameplay_layers`, which `model.trackedit._bundle_fields` does
    not walk.
    """
    from ..codecs import sgd as sgd_mod, sid as sid_mod
    from ..knowledge import resolve as resolve_mod

    codec = sgd_mod.SgdCodec()
    best = best_path = None
    found = []                              # [(path, GameData)]
    for path in sorted(paths):
        entry = os.path.basename(path)
        got = codec_base.attempt(codec, "parse", _read(path),
                                 codec_base.Context(source=path))
        if got.failed:
            unavailable["sgd:" + entry] = got.sentence()[:120]
            continue
        logical["files"].append(entry)
        found.append((path, got.value))
    if not found:
        return None
    # The stem is the longest common prefix the digit hangs off; taken from the
    # first file rather than passed in, because `_sibling_files` already
    # matched them by it.
    stem = os.path.splitext(os.path.basename(found[0][0]))[0][:-1]
    for path, game in found:
        if _legacy_layer_of(path, stem) == layer:
            best_path, best = path, game
    if best is None:
        # **The requested layer is not on this disc, and the bundle still has
        # to be a track.** The lowest-numbered layer is taken and named, so a
        # reader sees which one they got rather than an empty document.
        best_path, best = found[0]
    logical["source_file"] = os.path.basename(best_path)
    #: Which format the gameplay came out of. `trackimport` reads it to say the
    #: true thing about why an edit cannot go back, instead of *"this track
    #: ships no .bgd"* about a track that ships nine `.sgd`.
    logical["source_format"] = "sgd"
    logical["gameplay_layers_found"] = sorted(
        d for d in (_legacy_layer_of(p, stem) for p, _g in found)
        if d is not None)

    nodes = best.node_positions()
    logical["nodes"] = [[round(v, 3) for v in p] for p in nodes]
    logical["start_grid"] = [
        {"position": [round(v, 4) for v in p],
         "direction": [round(v, 6) for v in d]}
        for p, d in zip(best.grid_positions, best.grid_directions)]

    names = {}
    sid_path = _named_sibling(best_path, ".sid")
    if sid_path is not None:
        got = codec_base.attempt(sid_mod.SidCodec(), "parse", _read(sid_path),
                                 codec_base.Context(source=sid_path))
        if got.failed:
            unavailable["sid:" + os.path.basename(sid_path)] = \
                got.sentence()[:120]
        else:
            names = resolve_mod.legacy_names(best, got.value)
            if names:
                logical["names_source"] = os.path.basename(sid_path)
            else:
                unavailable["designer names"] = bundle_mod.unavailable_entry(
                    "%s sits beside this track and its slot count does not "
                    "match the blocks it should name, so no name was joined "
                    "to a record. A near miss would shift every name after "
                    "the gap onto the wrong object, which reads exactly like "
                    "a correct one." % os.path.basename(sid_path),
                    bundle_mod.UNAVAILABLE)
    else:
        unavailable["designer names"] = bundle_mod.unavailable_entry(
            "No .sid sits beside this track, so its objects carry index "
            "numbers rather than the names their designer typed. Only the "
            "Xbox builds ship one; the PlayStation 2 discs do not.",
            bundle_mod.EMPTY)

    node_names = names.get("node_positions") or []
    if node_names:
        logical["node_names"] = node_names

    if best.spline_partitions_nodes():
        spline_names = names.get("splines") or []
        rows = []
        for index, kind, discipline, first, count in best.splines():
            points = [[round(v, 4) for v in p]
                      for p in nodes[first:first + count]]
            row = {
                "index": index,
                # `SplineData.mType` and `mLaneDisc`, carried as the numbers
                # the file states. **Not named**: over 143 corpus files the
                # type takes 0, 1, 2 and 3, and 3 occurs exactly 143 times --
                # once per file — which is a finding and not a meaning. A
                # Generation 1 lane network name here would be a Burnout 2
                # fact asserted about a Burnout 1 record.
                "spline_type": kind,
                "lane_discipline": discipline,
                "first_node": first,
                "num_points": count,
                "centre": points,
                "breaks": _break_indices(points),
                "runs": _split_at_discontinuities(points),
            }
            if index < len(spline_names):
                row["name"] = spline_names[index]
            rows.append(row)
        logical["lanes"]["spline"] = rows
    else:
        unavailable["lanes"] = bundle_mod.unavailable_entry(
            "%s's splines do not tile its node array, so which nodes belong "
            "to which spline is not established for this file and no polyline "
            "was drawn. The nodes themselves are all here."
            % os.path.basename(best_path), bundle_mod.UNAVAILABLE)

    # **The four record blocks, typed from the build's own DWARF (T334).**
    # Each carries the members whose element type that DWARF resolves and
    # nothing else; `codecs.sgd` holds the offsets and the falsifier for every
    # field. The keys are Generation 1's wherever the meaning is the same, so
    # the add-on draws a Burnout 1 trigger with the code that draws a
    # Burnout 2 one.
    logical["trigger_groups"] = _round_rows(best.triggers(), names.get(
        "triggers"))
    logical["checkpoints"] = [t for t in logical["trigger_groups"]
                              if t.get("kind") == "checkpoint"]
    logical["traffic_lights"] = _round_rows(best.traffic_lights(),
                                            names.get("traffic_lights"))
    logical["hotspots"] = _round_rows(best.hotspots(), names.get("hotspots"))

    # **Under Generation 1's own key, and the sentence this replaced was
    # wrong twice.** It read *"a traffic generator has no Generation 1
    # counterpart in this bundle, so it takes the list the Generation 2/3
    # exporter uses for records the vocabulary has no key for"*. Generation 1
    # gained `logical.traffic_generators` in Phase F, so the premise expired;
    # and the consequence was worse than the premise, because
    # `logical.gameplay_layers` is classified by nothing --
    # `model.trackedit.PROJECTION` has no row for it, `_bundle_fields` does
    # not walk it, and `model.trackledger` reported it as the **only**
    # `UNKNOWN` category in either generation.
    #
    # So a Generation 0 traffic generator was decoded, drawn, and unaddressed:
    # an edit to one passed through the whole pipeline and vanished. Nothing
    # needed reverse engineering to fix it — `codecs.sgd.RECORD_SCHEMA`
    # already types seven of its fields and the writer is proven on 1,909 of
    # 1,909 files. What was missing was the key. **T434.**
    #
    # The two generations' records are not the same fields — Generation 0's
    # names a spline and a spawn node and resolves a position; Generation 1's
    # names a traffic lane and two segment indices and resolves none — and
    # that is fine: `PROJECTION` is keyed by path and a document carries one
    # generation's fields. It is the same rule `_legacy` already follows,
    # *"the keys are Generation 1's wherever the meaning is the same"*.
    generators = _round_rows(best.traffic_generators(), None)
    if generators:
        logical["traffic_generators"] = generators

    # **What is still missing is now members, not blocks.** Every one of the
    # four record types is declared in the build's own DWARF-1 with named
    # members and byte offsets; what it renders `void[]` — an array whose
    # element type did not resolve — is left unread, because a 384-byte array
    # read as anything would be an invention.
    unread = [(name, n) for name, n in
              (("TriggerData", 8), ("TrafficGenData", 8),
               ("HotspotData", 8), ("TrafficLightData", 3))
              if best.count({"TriggerData": 2, "TrafficGenData": 3,
                             "HotspotData": 4, "TrafficLightData": 6}[name])]
    if unread:
        unavailable["gameplay"] = bundle_mod.unavailable_entry(
            "read and included: this track's triggers, traffic generators, "
            "hotspots and traffic lights are in this bundle, typed from the "
            "build's own DWARF-1. What is **not** read is the members that "
            "DWARF renders as untyped arrays — %s — whose extents are known "
            "and whose element types are not."
            % ", ".join("%d of %s" % (n, name) for name, n in unread),
            bundle_mod.EXPORTED)
    return best


def logical_document(psw_path, stem, layer=DEFAULT_LAYER, world=None):
    """The track's gameplay objects and replay cameras, with nothing visual.

    **Extracted so the return path reads the same projection it wrote.**
    `model.trackedit` compares an edited bundle against what the files say
    now, and the only way that comparison is apples-to-apples is if one
    function produced both sides — including the rounding, which otherwise
    reports every position on the track as edited.

    Returns `(logical, cameras, unavailable, track)` where `track` is the
    parsed `.bgd` for the requested layer, or None. Handing the parsed model
    back rather than re-parsing it in the caller matters: an importer that
    opened the file a second time could be looking at a different one.
    """
    require_track_authoring(psw_path, 'track logical bundle', world)
    from ..codecs import bgd

    # **Every key the document can carry, present from the start.**
    #
    # `checkpoints` used to be created only inside `if best is not None`, and
    # `build()` read it unconditionally, so a world with no `.bgd` at the
    # requested gameplay layer raised `KeyError: 'checkpoints'` — which Tk
    # rendered as a message box containing the single word `'checkpoints'`,
    # because `str(KeyError)` is the key and nothing else.
    #
    # Measured 2026-08-03: **23 of the 26 world files on the Japanese retail
    # disc (SLPS-25351)**, whose track folders carry only layer-5 crash
    # segments and no race-layer `.bgd` at all. Not a lookup failure — that
    # disc genuinely ships no gameplay data at layer 1, which is a case this
    # function was written to survive. The seven defaults below existed
    # precisely for it; one key escaped them.
    #
    # The rule: a document's shape may not depend on which branch ran.
    logical = {"trigger_groups": [], "traffic_lights": [], "hotspots": [],
               "lanes": {}, "nodes": [], "start_grid": [], "files": [],
               "checkpoints": []}
    unavailable = {}
    bgd_codec = bgd.BgdCodec()
    best = None
    for path in _sibling_files(psw_path, stem, ".bgd"):
        entry = os.path.basename(path)
        try:
            t = bgd_codec.parse(_read(path), codec_base.Context(source=path))
        except Exception as exc:                            # noqa: BLE001
            unavailable.setdefault("bgd:" + entry, str(exc)[:90])
            continue
        logical["files"].append(entry)
        # **The engine picks by game mode, not by size.** `CGameData::Setup(
        # EGameModeUniqueTypes, signed char, void *)` at 0x0022B750 in the
        # Aug 5 prototype formats `%s%s%1x_%02x.bgd` with
        #
        #     %1x  = EGameModeUniqueTypes + 1      (addiu $t0, $s2, 1)
        #     %02x = the signed char argument      (the zone)
        #
        # so the layer digit *is* the game mode, offset by one. There is no
        # "best" layer — there is the layer belonging to the mode being
        # played, and asking for one without naming a mode is the question
        # that produced the bug this replaces.
        #
        # An earlier version took the layer with the most nodes, which picked
        # **`APTL5_02` — a crash junction** over the race layer, and exported
        # its 5 trigger groups in place of the race layer's 16.
        if _layer_of(entry) == layer:
            best = t
            logical["source_file"] = entry
    if best is not None:
        nodes = _nodes(best)
        logical["nodes"] = [[round(v, 3) for v in p] for p in nodes]
        logical["start_grid"] = [
            {"position": [round(v, 4) for v in p[:3]],
             "direction": [round(v, 6) for v in d[:3]]}
            for p, d in zip(best.start_positions, best.start_directions)]
        for name in ("trigger_groups", "traffic_lights", "hotspots"):
            blk = best.block(name)
            if blk:
                logical[name] = bgd.typed_records(best, blk)
        # **Name the trigger kind.** `ETriggerType` is recovered, so a trigger
        # group can say what it is instead of carrying a bare integer that an
        # importer has to guess at. Checkpoints stop being invisible here.
        for group in logical["trigger_groups"]:
            named = bgd.trigger_type_name(group.get("type"))
            if named:
                group["kind"] = named
                group["enumerator"] = bgd.TRIGGER_ENUMERATORS[group["type"]]
        logical["checkpoints"] = [g for g in logical["trigger_groups"]
                                  if g.get("kind") == "checkpoint"]
        for prefix in ("racing", "ai", "traffic"):
            logical["lanes"][prefix] = _lanes(best, nodes, prefix)
        _traffic_tail(best, logical, unavailable)
        _trigger_semantics(best, logical)
    if best is None:
        # **Say why the gameplay objects are absent.** The export survives
        # this — the world, its materials and its textures are all still
        # projected — but a bundle with no lanes, no triggers and no
        # checkpoints is indistinguishable from a track that has none unless
        # somebody says so. Which files *were* found is the useful half: it
        # is what tells a reader "this disc ships crash segments only".
        # **Name the thing, then the file.** A modder knows what a checkpoint
        # is and may never have heard of a `.bgd`; naming only the extension
        # says nothing about what is missing or whether it matters. Naming
        # only the concept hides the filename from somebody who wants to go
        # and look for it. So: concept first, extension in parentheses.
        # **Plain English, and the right state.** This read as a 240-character
        # paragraph naming a file extension, and it reported as a *failure*.
        # It is neither: a track that ships no crash layer is a complete track.
        #
        # **But "no layer" and "no reader" are different sentences, and this
        # said the first when the second was true.** Generation 0 does not
        # write `.bgd` at all — it writes `.sgd` (`SGDVER`), and this loop
        # asks only for `.bgd`. So every Burnout 1 track exported reporting
        # *"This track has no race layer"* while **ten `.sgd` and ten `.sid`
        # sat in the same directory**, and a reader had no way to tell a track
        # that ships no gameplay from one whose gameplay the SDK never opened.
        # `codecs.sgd` locates all thirteen blocks and decodes the node
        # positions and splines; what does not exist is the projection from
        # them into this document. The state is therefore UNAVAILABLE — the
        # SDK is the subject — and not EMPTY.
        #
        # **That entry is now the fallback and not the answer.** `_legacy`
        # projects the four things a `.sgd` states outright — the node graph,
        # the splines that partition it, the start grid and, where a `.sid`
        # sits beside the file, the designer's own name for each record — and
        # `unavailable["gameplay"]` names what is still missing rather than the
        # whole subsystem.
        legacy = [p for p in _sibling_files(psw_path, stem, ".sgd")
                  if not _is_camera_reel(p)]
        if legacy:
            # **The parsed model comes back in the same slot the `.bgd` uses.**
            # `tools.trackimport` needs something to write changes into, and
            # what it needs is *the gameplay model*, not *the .bgd model* --
            # `logical["source_format"]` already says which codec produced it,
            # so one slot serves both generations and the return path does not
            # grow a second parameter.
            best = _legacy(legacy, layer, logical, unavailable)
        else:
            unavailable["gameplay"] = bundle_mod.unavailable_entry(
                "This track has no %s layer, so there are no lanes, triggers, "
                "checkpoints, traffic lights or start grid to place."
                % gamemode.label(layer).lower(),
                bundle_mod.EMPTY)
    # -- placed props, from the sibling static world ------------------------
    # **Here rather than in `build()`, and that placement is the identity
    # property.** `trackimport.plan` compares a bundle against *this* function
    # re-run, so a row `build()` wrote and this one did not would look like a
    # user edit on every single import — the exact failure that made
    # `logical_document` exist. One function produces both sides, rounding
    # included.
    #
    # A prop's geometry rides in `geometry.glb` with the rest of the resident
    # world; these rows are what make it *diffable*, because `trackedit`
    # compares fields and not meshes. Without them a prop moved in Blender
    # would change the GLB, change nothing the diff could see, and be reported
    # as a clean round trip.
    # **The key exists when the generation has the array, not always**, and
    # that is the one place this document's shape may legitimately vary.
    # `PSSStaticWorld.mpProps` is Generation 1's; Generation 0's static world
    # is a different format (`0xF00D`) that `codecs.pss` declines and that
    # declares no prop array at all. Emitting an empty `props` for a Burnout 1
    # track made the loss ledger print `ROUND_TRIPS, 0 records` for it — a
    # claim that a subsystem which cannot exist there would round-trip if it
    # did. The rule the defaults above enforce is that the shape may not depend
    # on **which branch ran**; it may depend on what the file is.
    #
    # **The file decides, by declaring the count — not the title and not the
    # generation label.** `PSSStaticWorld` carries `mnNumPropObjects`;
    # Generation 0's static world is a different layout whose header has no
    # such field, so `counts` simply has no `prop_objects` key and this asks
    # for exactly that. A Generation 1 world that declares the count and
    # places nothing still gets the key, and gets an empty list, which is the
    # true statement about it.
    static_model = _static_world_model(psw_path, stem)
    if (static_model is not None
            and (getattr(static_model, "counts", None) or {}).get(
                "prop_objects") is not None):
        logical["props"] = _prop_rows(static_model)

    # **Coronas, on the same shape rule as props: the file decides.** A
    # Generation 1 unit declares `mnNumCoronas[4]`/`mpCoronas[4]`; Generation
    # 0 declares one 12-byte `CoronaData` and `codecs.psw` refuses to walk it
    # through the wrong layout. So the key exists when the world's declared
    # layout has the arrays, and a Generation 1 track that places none still
    # gets the key and an empty list — which is the true statement about it.
    # Emitting an empty `coronas` for a Burnout 1 track would claim a
    # subsystem that cannot exist there would round-trip if it did.
    world_model = _streamed_world_model(psw_path, world)
    if world_model is not None and getattr(
            world_model, "declares_coronas", False):
        logical["coronas"] = _corona_rows(world_model)

    # **Instances, on the same shape rule, and gated on the one thing a `.psw`
    # cannot state about itself.** The array lengths live in the sibling
    # `.pss`; without them `instance_placements` returns nothing rather than
    # walking until an entry stops looking plausible — a walk that was tried
    # and produced 10,081 overlapping spans on PS2. So the key exists when the
    # counts are available, and a world that declares the arrays and places
    # nothing still gets the key and an empty list.
    if world_model is not None and static_model is not None:
        counts = getattr(static_model, "counts", None)
        if counts and counts.get("instances") is not None:
            world_model.instance_counts = counts
            logical["instances"] = _instance_rows(world_model, counts)

    camera_sets, camera_refusals = _cameras(psw_path, stem)
    unavailable.update(camera_refusals)
    # **Zero cameras with nothing said is the omission the `unavailable`
    # contract exists to prevent**, and Generation 0 hit it: `_cameras` reads
    # `.bcd`, Burnout 1 has none, and the bundle came back with an empty
    # `cameras` list and no entry beside it — indistinguishable from a track
    # whose camera file will not parse.
    #
    # What is beside a Burnout 1 track is `<stem>RPC.SGD`, and its block 7 is
    # **44-byte oriented placements**: the vector at +12 is unit length on
    # **4,738 of 4,738** records across 137 corpus files, and the position at
    # +0 falls inside the track's own node bounding box on 4,733 of them.
    # `block_7` is non-zero on 130 of 142 `*RPC.SGD` and on 7 of 1,767 other
    # `.sgd`. That is enough to say the records are there and that nobody
    # reads them; it is not enough to publish them as cameras, so the entry
    # says exactly that and no camera is invented.
    if not camera_sets and not camera_refusals:
        reels = [p for p in _sibling_files(psw_path, stem, ".sgd")
                 if _is_camera_reel(p)]
        if reels:
            camera_sets.extend(_reel_cameras(reels, logical, unavailable))
    return logical, camera_sets, unavailable, best


def _reel_cameras(reels, logical, unavailable):
    """Burnout 1's replay cameras, in the shape a `.bcd` set already takes.

    **T333.** Block 7 is `ReplayCamera` — 44 bytes, twenty members, declared
    in the build's own DWARF-1 — so these are read rather than described.
    They go out through `doc["cameras"]`, the key Generation 1's `.bcd` sets
    use, so the Blender add-on builds a Burnout 1 replay camera with the code
    that builds a Burnout 2 one.

    **A Generation 0 camera states a direction where a Generation 1 one states
    a quaternion**, and this does not convert between them: the row carries
    `direction`, the importer turns it into a rotation with Blender's own
    `to_track_quat`, and the difference stays visible in the manifest. A
    `ReplayCamera` declares **no roll member**, so "look along this vector with
    world up" is what the record says and not an assumption added here.

    The reel's sibling `.sid` names these records where one exists — a fourth
    independent witness to what the block is, and the names ride along.
    """
    from ..codecs import sgd as sgd_mod, sid as sid_mod
    from ..knowledge import resolve as resolve_mod

    sets, names, records, sources, refused = [], [], 0, [], []
    for path in sorted(reels):
        entry = os.path.basename(path)
        sources.append(entry)
        got = codec_base.attempt(sgd_mod.SgdCodec(), "parse", _read(path),
                                 codec_base.Context(source=path))
        if got.failed:
            refused.append(entry)
            unavailable["sgd:" + entry] = got.sentence()[:120]
            continue
        game = got.value
        records += game.count(7)
        rows = game.replay_cameras()

        joined = {}
        sid_path = _named_sibling(path, ".sid")
        if sid_path is not None:
            gotsid = codec_base.attempt(sid_mod.SidCodec(), "parse",
                                        _read(sid_path),
                                        codec_base.Context(source=sid_path))
            if not gotsid.failed:
                joined = resolve_mod.legacy_names(game, gotsid.value)
        run = joined.get("block_7") or []
        names.extend(run)

        cameras = []
        for row in rows:
            cam = {"index": row["index"],
                   "position": [round(float(v), 4) for v in row["position"]],
                   "direction": [round(float(v), 6) for v in row["direction"]]}
            for key, value in sorted(row.items()):
                if key in ("index", "position", "direction", "offset"):
                    continue
                cam[key] = value
            if row["index"] < len(run):
                cam["name"] = run[row["index"]]
            cameras.append(cam)
        if cameras:
            sets.append({"layer": 0, "mode": "replay", "file": entry,
                         "cameras": cameras})
    if names:
        logical["replay_camera_names"] = names
    if sets:
        drawn = sum(len(s["cameras"]) for s in sets)
        unavailable["replay cameras"] = bundle_mod.unavailable_entry(
            "read and included: %d ReplayCamera records from %s. The record "
            "is declared in this build's own DWARF-1 with all twenty members; "
            "what it does not state is the unit of mFOV, so that byte travels "
            "raw as `fov_raw` and nothing converts it, and mStartNode is "
            "carried unresolved because a ReplayCamera names no spline for it "
            "to be relative to." % (drawn, ", ".join(sources)),
            bundle_mod.EXPORTED)
    else:
        unavailable["replay cameras"] = bundle_mod.unavailable_entry(
            "This Generation 0 track keeps its replay camera placements in %s "
            "rather than in a .bcd file, and %s."
            % (", ".join(sources),
               "those files did not read" if refused
               else "block 7 is empty in %d of them" % len(sources)),
            bundle_mod.UNAVAILABLE)
    return sets


def _named_sibling(path, ext):
    """`<path stem><ext>` beside `path`, matched case-insensitively, or None.

    The three platform trees disagree about case — `EU21.SID` on one disc and
    `eu21.sid` on another — so composing a name and calling `os.path.isfile`
    finds it on Windows and misses it on a case-sensitive host.
    """
    from ..core import openable, xboxtracklayout
    want = (os.path.splitext(os.path.basename(path))[0] + ext).lower()
    for entry, full in (tuple(openable.siblings(path))
                        + tuple(xboxtracklayout.companions(path))):
        if entry.lower() == want:
            return full
    return None


#: Which engine generation each gameplay codec's output belongs to. A codec is
#: a **structural** witness — it ran because the bytes matched its format --
#: where the extension beside it is only a name.
GENERATION_OF_FORMAT = {"sgd": "gen0", "bgd": "gen1"}


class GenerationUnknown(Exception):
    """The exporter cannot say which engine generation this track is.

    **Refused rather than defaulted.** The resource rows decide what a modder
    is told about ownership, sharing and editability of every subsystem, so
    handing a track the wrong generation's rows is telling them the wrong
    thing about their own files — silently, and in the one place they would
    look to check.
    """


def _generation_of(world, logical, psw_path):
    """Which engine generation this track is, from two structural witnesses.

    **This was `"gen0" if logical.get("source_format") == "sgd" else "gen1"`,
    and the `else` was the defect (T435).** One witness with a default is not
    a discriminator: a Burnout 1 world whose `.sgd` the exporter did not find
    leaves `source_format` unset and was handed **Generation 1's** resource
    rows — different owners, different sharing sentences, a `pvs` row the
    file does not have and no `splines` row for the network it does.

    Two witnesses now, and neither is a name:

    * the **world's own declared layout** — `codecs.psw` solves `gen0` or
      `gen1` from the unit layout the bytes carry, and it is always available
      because the file has already been parsed;
    * the **gameplay codec that ran**, which is structural for the same
      reason a codec is: it claimed the bytes.

    They must agree. A disagreement is a finding rather than a tie to break,
    and a track with neither is refused — `GenerationUnknown` — because
    every honest answer here is better than a guess dressed as a default.
    """
    from ..codecs.psw import require_authorable
    require_authorable(world, '_generation_of')
    declared = getattr(getattr(world, "layout", None), "generation", None)
    from_codec = GENERATION_OF_FORMAT.get(logical.get("source_format"))
    if declared and from_codec and declared != from_codec:
        raise GenerationUnknown(
            "%s declares engine generation %s in its unit layout and its "
            "gameplay half was read by the %s codec, which is %s. Two "
            "structural witnesses disagree, so this track is not exported "
            "with either generation's resource model."
            % (os.path.basename(psw_path), declared,
               logical.get("source_format"), from_codec))
    generation = declared or from_codec
    if generation not in ("gen0", "gen1"):
        raise GenerationUnknown(
            "%s does not declare an engine generation this exporter models. "
            "The world's unit layout says %r and its gameplay half says %r; "
            "the resource model has rows for gen0 and gen1 only."
            % (os.path.basename(psw_path), declared,
               logical.get("source_format")))
    return generation


def _resource_provenance(psw_path, logical, collision_sectors, camera_sets,
                         platform, generation):
    """`model.trackresource`'s model for this track, with the files it found.

    **Consumers are read from the disc, never from the model.** The model says
    which builds a platform *declares*; only a directory listing says which are
    there, and a bundle that named an absent file would send the importer
    looking for it.

    `generation` is decided by `_generation_of` from two structural witnesses
    and passed in, so this function cannot reach for a default — which is
    what it used to do, and is **T435**.
    """
    worlds = _collision_consumers(psw_path)
    static = _named_sibling(psw_path, ".pss")
    resident = [os.path.basename(static)] if static else []
    layer_file = logical.get("source_file")
    layer = [layer_file] if layer_file else []
    cameras = sorted({os.path.basename(c["file"]) for c in camera_sets
                      if c.get("file")})

    # Which consumers each owner's resources have. A resource whose list is
    # empty is `present: False` — the track ships no such file, which is a
    # fact about this track and not a gap in the model.
    by_key = {"collision": worlds, "world-geometry": worlds,
              "pvs": worlds, "unit-header": worlds, "coronas": worlds,
              "resident-scenery": resident, "environment": resident,
              "props": resident,
              "replay-cameras": cameras, "camera-reel": cameras}

    # **Identity is observed, never assumed** — and only where it was actually
    # compared. Collision was: the fan-out reads the same sectors back out of
    # every consumer before it writes. Nothing else here compares its copies,
    # so nothing else claims to know.
    identical = {"collision": True if len(worlds) > 1 and collision_sectors
                 else None}

    out = []
    for res in trackresource.resources(generation):
        if not trackresource.consumers_for(res, platform):
            continue                    # this platform does not have it
        files = by_key.get(res.key, layer)
        out.append(trackresource.provenance(
            res, platform, files, identical.get(res.key), present=bool(files)))
    return out


def _collision_consumers(psw_path):
    """The world builds that carry this track's collision, as they are on disc.

    Names, not paths: a bundle travels, and an absolute path from the machine
    that exported it means nothing on the machine that imports it. The first
    entry is always the world the export started from.

    A build the platform does not have is simply not found — Burnout 2 has no
    `.p1w` and Burnout 1 GameCube no `.p2w` — so this records what exists
    rather than what `model.trackresource` says could.
    """
    out = [os.path.basename(psw_path)]
    ext = os.path.splitext(psw_path)[1].lower()
    for candidate in trackresource.sibling_builds(ext):
        sibling = _named_sibling(psw_path, candidate)
        if sibling is not None:
            out.append(os.path.basename(sibling))
    return out


def _layer_field(layer, logical):
    """The manifest's `gameplay_layer`, named only where a name is licensed."""
    if logical.get("source_format") == "sgd":
        return {"layer": layer, "mode": None, "enumerator": None,
                "label": "layer %d" % layer,
                "note": "Generation 0 formats the digit itself "
                        "(%s%s\\%s%1d.sgd) and what it selects is not "
                        "established. model.gamemode's enumerators are "
                        "Burnout 2's and are deliberately not applied here."}
    found = gamemode.describe(layer)
    if found:
        return found.as_dict()
    return {"layer": layer, "mode": None, "enumerator": None,
            "label": gamemode.label(layer)}



def _chevron_document(blob, static):
    """`chevrons.json`'s bytes for this static world, or None if it has none.

    Every slot is listed, disabled ones included: `mabChevronExists` is
    authored state — 20 of the corpus's 320 slots ship off — and a reader
    that only saw live slots could never turn one off or discover that one
    already is.
    """
    from ..model import chevronedit

    slots = chevronedit.slots(static)
    if not slots:
        return None
    rows = []
    for slot in slots:
        row = {"name": slot.name, "record": slot.record, "slot": slot.slot,
               "exists": slot.exists, "drawable": slot.drawable}
        if slot.drawable:
            row["positions"] = [[float(c) for c in v]
                                for v in chevronedit.vertices(blob, slot)]
        rows.append(row)
    # Compact for the reason `collision_data` is: a fidelity record nobody
    # reads by eye, and the indentation costs more than the data.
    return json.dumps({"source": os.path.basename(getattr(static, "source", "")
                                                  or ""),
                       "chevrons": rows},
                      separators=(",", ":")).encode("utf-8")


def build(psw_path, outdir, layer=DEFAULT_LAYER):
    """Write the bundle. Returns a summary dict.

    **Asks the same classifier the UI asks.** A CLI that accepts what the GUI
    refuses (or the reverse) is how the two came to disagree about `.pss` in
    the first place; the check lives in `core.trackasset` and this raises the
    verdict's own sentence rather than composing a second one.
    """
    from ..codecs import pss, psw
    from ..core import trackasset
    from ..knowledge import (filepictures, materialstates, stillscene,
                             resolve as resolve_mod)
    from ..model import gltf as gltf_mod, export as export_mod
    from ..model import trackedit as trackedit_mod

    verdict = trackasset.classify(psw_path)
    if not verdict:
        raise ValueError(verdict.reason)

    folder = os.path.dirname(os.path.abspath(psw_path))
    stem = os.path.splitext(os.path.basename(psw_path))[0]
    platform = "gc" if _read(psw_path)[:2] == b"\x00\x00" else "ps2"
    ctx = codec_base.Context(source=psw_path)

    world_codec = psw.PswCodec()
    world = world_codec.parse(_read(psw_path), ctx)
    from ..codecs.psw import require_authorable
    require_authorable(world, "trackexport parsed world")
    if world.indexed_records:
        platform = "xbox"
    if world.endian == ">":
        platform = "gc"         # Burnout 1's opens with a magic, not a zero
    world.source = psw_path
    # **A track is two files.** The `.psw` is the road and the buildings beside
    # it; the sky, the backdrops behind the skyline, the water, the chevrons,
    # the instanced scenery and the props are all in the sibling `.pss`, which
    # this exporter opened for its rasters and never asked for geometry. See
    # `knowledge.resolve.track_world_scene`.
    scene, resident_notes = resolve_mod.track_world_scene(
        psw_path, world, world_codec)
    resident = [i for i, m in enumerate(scene.meshes)
                if resolve_mod.role_of(m.name)[0] in resolve_mod.RESIDENT_ROLES]
    resident_set = set(resident)
    resident_drawn = sum(1 for index, _t, _l in scene.placements()
                         if index in resident_set)

    images, static, static_blob = {}, None, b""
    static_refusal = ""
    #: `{texture name: (alphaMode, alphaCutoff)}` the `.pss` declares. Empty
    #: where there is no static half or it refused, in which case
    #: `gltf.glb_bytes` falls back to inferring from the raster — which is
    #: correct, because then there is no declaration to prefer.
    declared_alpha = {}
    static_path = resolve_mod._static_world_for(psw_path, stem)
    if static_path:
        pss_codec = pss.PssCodec()
        static_blob = _read(static_path)
        # **A refused companion is a report, never an abort.** `codecs/pss.py`
        # recognizes Generation 0's `0xF00D` static world and declines it, so
        # parsing it unguarded raised straight out of `build()` — and every
        # Burnout 1 track failed to export *entirely*, losing its collision
        # surface, its node graph, its triggers and its symbol table because
        # one of five files could not be read.
        #
        # This is the `'checkpoints'` KeyError with a different key: the
        # document's shape must not depend on which branch ran. The static half
        # contributes textures and nothing else, so its absence costs textures
        # and is named below.
        try:
            static = pss_codec.parse(static_blob,
                                     codec_base.Context(source=static_path))
        except BinaryError as exc:
            static, static_blob, static_refusal = None, b"", str(exc)
        else:
            from ..knowledge import trackcompanion
            if not trackcompanion.belongs(world, static_path, static):
                static, static_blob = None, b""
                static_refusal = "it belongs to another track"
        if static is not None:
            images = {t.label: t for t in pss_codec.images(static) if t.rgba}
            # **The engine's own blend decision, not a reading of the
            # picture.** A `.pss` states `ALPHA_1` and `TEST_1` per material;
            # passing them as a dict makes `gltf.glb_bytes` skip the histogram
            # inference entirely. Measured, the two disagree on 41.38% of
            # Generation 1 materials — including the ribbed concrete wall that
            # exported see-through while its own register says `Cs`.
            declared_alpha = resolve_mod.static_world_declared_alpha(
                static, pss_codec)
    # A Burnout 1 world states its own (`b1gcworld`, `b1blend`), and that
    # comes first for a picture its sky wears too.
    declared_alpha = dict(declared_alpha, **scene.material_alpha)

    # **A Generation 0 world carries its own textures and the static half
    # carries the sky.** The `.psw` arena is the roads, curbs and buildings;
    # the `.pss` is sun, envmaps, sky and water. Both belong in the bundle,
    # and the world's win a name clash because the world is what is being
    # exported.
    for name, track in (getattr(world, "world_textures", None) or {}).items():
        images.setdefault(name, track)
    _alias_unbound_materials(scene, images, declared_alpha)
    arrow = static.chevron_picture if static is not None else ""
    if arrow and arrow not in images \
            and arrow in export_mod.material_names(scene):
        images.update(resolve_mod.dictionary_images(psw_path, [arrow]))
    resolve_mod.set_far_copies_apart(scene, world)
    # Last, so the names it adds reach the GLB and the manifest alike and
    # never the texture files, which stay one per picture.
    pictures = dict(images)
    materialstates.settle(images, declared_alpha)
    scene.material_alpha = declared_alpha
    materialstates.hold_edges(scene)
    blend = materialstates.split(scene, images, declared_alpha)
    stillscene.state_ground(scene, images, blend)
    grounds = filepictures.state_ground(scene, images)
    shapes = materialstates.shapes(images, declared_alpha)
    glb = gltf_mod.glb_bytes(scene, textures=images, source_name=stem,
                             blended=declared_alpha, blend=blend,
                             overbright=True)
    images = pictures

    # -- textures as files, not only as pixels inside the GLB --------------
    # **The GLB's copies are derived; these are canonical.** A glTF image is
    # RGBA, so the palette and the index array — the form the engine stores
    # and the only form the SDK can write back — do not survive it. Carrying
    # the raster as an indexed PNG beside the GLB is what makes a texture edit
    # able to return to the game, and it is the difference between the package
    # being an interchange format and being the asset.
    texture_payloads, texture_index = {}, []
    if static is not None:
        sites = textureedit.world_sites(static)
        editable = textureedit.images_from_sites(
            static_blob, sites, os.path.basename(static_path))
        # **Two different reasons, and only one of them was true here.**
        # A `.pss` raster on a platform with no encoder is view-only because
        # the encoder is missing. A Generation 0 *world* raster is view-only
        # for an unrelated reason: `model.pixels` re-encodes PS2 rasters
        # byte-exact (5,786 of 5,786), and what does not exist is a
        # `RasterSite` producer for the streamed `.psw` arena. Printing the
        # platform sentence over 72 of `EU2`'s 80 textures sent a reader
        # looking for an encoder that is already written.
        from_world = (set() if platform == "gc" else
                      set(getattr(world, "world_textures", None) or {}))
        texture_payloads, texture_index = textureedit.project(
            editable, view_only=list(images.values()),
            reason=dict.fromkeys(
                from_world,
                "this raster is streamed inside the .psw itself and the SDK "
                "has no writer for that arena, so this PNG is a picture of "
                "the texture rather than the texture. The pixels themselves "
                "re-encode exactly; what is missing is a place to put them"
            ) | {None: (
                "this platform's rasters decode and the SDK has no encoder "
                "for them yet, so this PNG is a picture of the texture "
                "rather than the texture")})

    # -- the logical track -------------------------------------------------
    wanted_layer = layer
    logical, camera_sets, unavailable, _best = logical_document(
        psw_path, stem, wanted_layer, world=world)

    # -- the atmosphere ----------------------------------------------------
    # **Fog is most of what the far half of a frame looks like**, and every
    # Burnout 1 and Burnout 2 track has reached Blender in clear air because
    # nothing asked the static world for the values it had already read. The
    # manifest key is the one `build_gen2` writes, so an importer that draws a
    # Generation 2/3 environment draws this one with the same code.
    environment = None
    if static is not None:
        environment = resolve_mod.static_world_environment(
            static, os.path.basename(static_path))
    if environment:
        logical["environment"] = environment
        # `model.mesh.Scene` carries the same dict for a consumer holding a
        # scene rather than a manifest — the Generation 2/3 producer already
        # sets this field and one owner keeps them the same shape.
        scene.environment = environment
    elif static is not None:
        unavailable["environment"] = bundle_mod.unavailable_entry(
            "%s carries no atmosphere block this SDK recognizes, so this "
            "bundle states no fog, lighting or sun."
            % os.path.basename(static_path), bundle_mod.UNAVAILABLE)

    # **Name what is missing.** An importer that shows nothing where a
    # subsystem should be must be able to say why, or a user cannot tell an
    # empty track from an unread one.
    if not images:
        # Three different facts, and a reader has to be able to tell them
        # apart: no companion at all, a companion in a format this codec does
        # not read, and a companion that read and yielded nothing.
        if not static_path:
            why = "The texture file that belongs beside this track is missing."
        elif static_refusal:
            why = ("This track's texture file is %s, which the SDK recognizes "
                   "and cannot read yet. The geometry, collision and gameplay "
                   "data in this bundle are unaffected."
                   % os.path.basename(static_path))
        else:
            why = ("The track's texture file was found but none of its images "
                   "could be read.")
        unavailable["textures"] = bundle_mod.unavailable_entry(
            why, bundle_mod.UNAVAILABLE)
    if not scene.meshes:
        unavailable["geometry"] = bundle_mod.unavailable_entry(
            "The SDK cannot read %s track meshes yet." % (
                "GameCube" if platform == "gc" else "this platform's"),
            bundle_mod.UNSUPPORTED)
    # **The resident half reports itself, present or absent.** Until this
    # sprint every Burnout 1 and Burnout 2 bundle silently had no sky, no
    # backdrops, no water and no chevrons, and the manifest said nothing --
    # because `unavailable` only ever covers subsystems the exporter attempts.
    for subsystem, why in resident_notes.items():
        unavailable[subsystem] = bundle_mod.unavailable_entry(
            why, bundle_mod.UNAVAILABLE)
    if resident:
        # **This sentence used to end "they arrive untextured", and explained
        # it by saying a `GsPS2RenderObject` "names neither a texture nor a
        # material slot". That was false about the file.** The record names its
        # material twice — `mpNiceUsefulPointer` at +8 and
        # `munNiceUsefulNumber` at +12 — and the two agree on 9,351 of 9,351
        # resident objects across 278 `.pss`. `pss.object_material` makes the
        # join now, so the count below is measured rather than asserted.
        # `resident` holds **indices into `scene.meshes`**, not meshes. Reading
        # `.materials` off an int silently yields None and printed "0 of 39".
        bound = sum(1 for i in resident if scene.meshes[i].materials)
        unavailable["resident world"] = bundle_mod.unavailable_entry(
            "read and included: %d objects from the resident world — the sky, "
            "the backdrops "
            "behind the skyline, the water, the chevrons and the instanced "
            "scenery — are inside geometry.glb, drawn %d times between them. "
            "%d of %d carry the material their own GsPS2RenderObject names."
            % (len(resident), resident_drawn, bound, len(resident)),
            bundle_mod.EXPORTED)
    elif static is not None:
        unavailable["resident world"] = bundle_mod.unavailable_entry(
            "%s read and yielded no drawable object."
            % os.path.basename(static_path), bundle_mod.UNSUPPORTED)
    # **The streamed material residue is a decision, not a failure**, and
    # saying so is the whole point of this entry.
    #
    # It read `UNAVAILABLE` — "could not be read" — and claimed the meshes
    # "reach Blender with no material". Both halves were wrong by 2026-08-15:
    # the data is read (every one of the 640 resolves a real `PSSMaterial`),
    # and `_alias_unbound_materials` now gives each one the picture its own
    # record names. What is withheld is a *PVS selection*, which is a
    # deliberate omission the SDK can explain — so the state is `OMITTED`,
    # and the two working subsystems that used to sit in `CouldNotBeRead`
    # beside it are gone from there for the same reason.
    residue = (world.material_residue()
               if callable(getattr(world, "material_residue", None)) else [])
    if residue:
        named = sum(1 for _u, _i, m, _r in residue if m is not None)
        unavailable["streamed material residue"] = \
            bundle_mod.unavailable_entry(
                "%d of %d streamed mesh(es) are drawn by the engine through a "
                "path the PVS material table does not describe. They are in "
                "the bundle and they carry their texture: %d name a material "
                "in their own record, and each is exported as "
                "'unbound:<texture>' — the picture is bound, the PVS "
                "selection is not. The prefix is the refusal: "
                "mesh_materials() means 'what the PVS selects' and these lie "
                "outside every unit's manMatIndices, so widening it would "
                "make the engine's own table say something it does not. "
                "First: %s"
                % (len(residue), len(list(world.meshes())), named,
                   residue[0][3]),
                bundle_mod.OMITTED)

    # -- collision ---------------------------------------------------------
    # **This row said "not yet put in a bundle" until 2026-08-04**, on the
    # strength of `COLLISION_STATUS.md`'s verdict that a `.psw`'s BSP tree is
    # not walkable. RenderWare 3.1's own `_rpCollBSPTreeInit` refuted it: the
    # tree's pointers are derived at load, not stored, so a null `leafNodes` is
    # the format working. See `model.collision`.
    collision_sectors = world.collision_sectors()
    collision_glb = collision_data = None
    collision_polys = collision_verts = 0
    if collision_sectors:
        unsound = []
        for sector in collision_sectors:
            problems = collision_mod.verify(sector)
            if problems:
                unsound.append((sector.unit, problems[0]))
            collision_polys += len(sector.polys)
            collision_verts += len(sector.vertices)
        collision_scene = mesh_mod.Scene(
            name="%s collision" % stem,
            meshes=[collision_mod.to_mesh(s, "collision_unit_%d" % s.unit)
                    for s in collision_sectors])
        collision_glb = gltf_mod.glb_bytes(collision_scene,
                                           source_name="%s_collision" % stem)
        # Compact rather than indented: this is a fidelity record nobody reads
        # by eye, and `indent=1` on 88,000 polygons costs megabytes of spaces.
        collision_data = json.dumps(
            {"source": os.path.basename(psw_path),
             "revision": collision_sectors[0].tree.revision,
             # **Provenance, not byte equality.** Collision is one authored
             # resource with several physical consumers, and the importer must
             # be able to tell "this world has one build" from "one build has
             # gone missing since the export". Nothing in the *bytes* can say
             # that — a lone `.PSW` and a `.PSW` whose `.P2W` was deleted look
             # identical — so the consumer list is recorded here, at the only
             # moment the answer is known.
             "consumers": _collision_consumers(psw_path),
             "sectors": [collision_mod.to_document(s)
                         for s in collision_sectors]},
            separators=(",", ":")).encode("utf-8")
        if unsound:
            # **Report it, do not drop it.** A sector that fails RW's own build
            # assertions is still the sector the disc ships; refusing to export
            # it would hide a real finding behind an empty subsystem.
            unavailable["collision tree"] = bundle_mod.unavailable_entry(
                "%d of %d collision sectors are malformed. The collision "
                "surface was exported anyway, because it is what the game "
                "ships." % (len(unsound), len(collision_sectors)),
                bundle_mod.UNAVAILABLE)
    else:
        unavailable["collision"] = bundle_mod.unavailable_entry(
            "This world has no collision data.", bundle_mod.EMPTY)

    # **A bundle must say which gameplay layer it is.** Before the enum was
    # recovered a bundle carried gameplay objects from an unnamed layer digit,
    # so nothing downstream could tell a race track's triggers from a crash
    # junction's — which is precisely how the "richest node count" heuristic
    # went unnoticed. The layer travels with the data now, named.
    present = []
    for entry in logical["files"]:
        digit = _layer_of(entry)
        if digit is None or any(p["layer"] == digit for p in present):
            continue
        found = gamemode.describe(digit)
        present.append(found.as_dict() if found else
                       {"layer": digit, "mode": gamemode.mode_of_layer(digit),
                        "enumerator": None,
                        "label": gamemode.label(digit)})
    present.sort(key=lambda p: p["layer"])

    doc = {
        # `kind` and `name` are `model.bundle`'s contract: a bundle that cannot
        # say what it is forces its reader to guess from the payload.
        "kind": "track",
        "light": LIGHT_AS_STORED,
        **_see_through(scene),
        "name": stem.upper(),
        "track": stem.upper(),          # kept: pre-2026-08-03 readers use it
        "projected_from": platform,
        "source": os.path.basename(psw_path),
        # **`model.gamemode` is Burnout 2's enum and may not be spoken over a
        # Burnout 1 file.** `eGAMEMODE_NORMAL` was recovered from
        # `CGameData::Setup`, which is Generation 1's loader; Generation 0
        # formats `%s%s\\%s%1d.sgd` and nothing has read *its* caller. So a
        # `.sgd`-sourced bundle carries the digit and no mode, no enumerator
        # and no label — the same refusal `_legacy_layer_of` makes, held all
        # the way out to the manifest rather than undone by the last line that
        # writes one.
        "gameplay_layer": _layer_field(wanted_layer, logical),
        "gameplay_layers_present": present,
        "materials": export_mod.material_names(scene),
        # **The alpha decision, carried per material and taken from the file.**
        # Same key and same reasoning as the Generation 2/3 manifest: the
        # add-on cannot import `srcsdk`, and Blender's glTF importer maps
        # `alphaMode` differently across versions, so an importer that inherits
        # the mapping is trusting a moving target. The value is the `.pss`'s own
        # `ALPHA_1`/`TEST_1` where it has one; a name absent from this map is
        # one the SDK could not resolve to a material, not one that is opaque.
        "material_alpha": dict((label, mode)
                               for label, (mode, _cut)
                               in sorted(declared_alpha.items())),
        "material_blend": blend,
        "cutout_shapes": shapes,
        "material_ground": grounds,
        # **The sky is a unit dome the engine draws around the camera**, so it
        # is carried at the identity and named here rather than dropped: an
        # importer hides it, the object count still reports it, and one click
        # in the outliner turns it on. Hiding is not omitting. Same mechanism
        # and same manifest key the Generation 2/3 collision layer uses.
        "non_render_roles": list(resolve_mod.RESIDENT_NON_RENDER_ROLES)
        + [resolve_mod.FAR_COPY],
        # **Where each `.pss` array belongs in the outliner, and which
        # coordinate space it is in.** Projected for the same reason the line
        # above is: the add-on cannot import `srcsdk`, and a second copy of
        # this table would go stale the first time an array changed container.
        # An importer that does not find this key keeps the older single
        # `Resident scenery` collection, so an old bundle opens unchanged.
        "resident_layout": resolve_mod.resident_layout(),
        # **Which of the six authoring states each bundle field is in.**
        # `model.trackedit` classifies every field it projects, and until this
        # traveled the add-on and the Explorer both had to render the
        # three-value `editability`, on which four different obstacles
        # collapse — so `mrCollisionWorldIntensity`, refused because nobody
        # has measured what it does, read identically to a record count, which
        # is refused because writing it relayouts the file. The legend travels
        # with the map for the same reason `label_for` does.
        "authoring_states": dict(
            (path, row["state"])
            for path, row in trackedit_mod.field_states().items()),
        "authoring_legend": [{"state": s, "why": w}
                             for s, w in trackedit_mod.STATE_MEANING],
        "counts": {
            "meshes": len(scene.meshes),
            "placements": len(scene.placements()),
            # The `.pss` half, counted separately from the `.psw` half so a
            # reader can see which file each number came from.
            "resident_meshes": len(resident),
            "resident_placements": resident_drawn,
            "triangles": sum(len(m.triangles) for m in scene.meshes),
            "materials": len(export_mod.material_names(scene)),
            "textures": len(texture_index) or len(images),
            "textures_editable": sum(1 for e in texture_index
                                     if e["editable"]),
            "nodes": len(logical["nodes"]),
            "trigger_groups": len(logical["trigger_groups"]),
            "checkpoints": len(logical["checkpoints"]),
            "traffic_lights": len(logical["traffic_lights"]),
            "hotspots": len(logical["hotspots"]),
            # `triggers` is the record array; `trigger_groups` above is the
            # places. They are different numbers — 47 against 21 on APTS --
            # and reporting only the second made a track look like it held
            # half its gameplay.
            "triggers": len(logical.get("triggers") or ()),
            "traffic_hulls": len(logical.get("traffic_hulls") or ()),
            "traffic_generators": len(logical.get("traffic_generators") or ()),
            "traffic_fillers": len(logical.get("traffic_fillers") or ()),
            "corners": len(logical.get("corners") or ()),
            # Placed props, from the sibling `.pss`. Counted separately from
            # `resident_placements` because that number is every drawn copy of
            # every resident object and this one is the editable subset.
            "props": len(logical.get("props") or ()),
            "start_grid": len(logical["start_grid"]),
            "collision_sectors": len(collision_sectors),
            "collision_polygons": collision_polys,
            "collision_vertices": collision_verts,
        },
        "cameras": camera_sets,
        # **What is in `textures/`, and which of it can go back.** Without this
        # the folder is a pile of PNGs with no way to tell an editable raster
        # from a picture of one, and a user learns the difference only when an
        # import refuses.
        bundle_mod.TEXTURE_INDEX: texture_index,
        "logical": logical,
        # Blender uses this to decide whether a topology edit has a native
        # replacement writer. A source filename alone cannot say which world
        # unit layout the game loads.
        "world_generation": _generation_of(world, logical, psw_path),
        # **Which colour-decode rule the GLB's vertex colors came out of.**
        # The return path joins Blender's colors against a fresh decode, and a
        # bundle exported before the 2026-12-08 `ps2mesh` change holds blue
        # one level lower on every vertex whose array is not the ADC carrier.
        # Stamped so `trackimport` can tell the two apart (`model.bundle.
        # COLOUR_DECODE`).
        bundle_mod.COLOUR_DECODE: ps2mesh.COLOUR_DECODE_CONVENTION,
        # The native resident writer needs the exact static half as well as
        # the `.psw` identity. A filename or matching population is too weak
        # to repoint a live DMA chain from an edited Blender scene.
        "static_source_ref": (bundle_mod.source_ref(static_path)
                              if static is not None and static_path else None),
        # **The ownership model, projected once.** Blender builds its hierarchy
        # from this and the Explorer prints its warnings from it, because the
        # add-on runs outside the checkout and cannot ask `model.trackresource`
        # itself. Writing it here means the write plan and the warning come
        # from one place by construction.
        bundle_mod.RESOURCES: _resource_provenance(
            psw_path, logical, collision_sectors, camera_sets, platform,
            _generation_of(world, logical, psw_path)),
        "unavailable": unavailable,
    }
    doc["counts"]["replay_cameras"] = sum(len(c["cameras"])
                                          for c in doc["cameras"])
    doc["counts"]["lanes"] = sum(len(v) for v in logical["lanes"].values())
    payloads = {bundle_mod.COLLISION_GEOMETRY: collision_glb,
                bundle_mod.COLLISION_DATA: collision_data}
    # **Chevrons, as a record beside the mesh.** They already reach Blender
    # inside `glb` — as `chevron[N] PRELITWORLD` — and `glb` reaches no
    # writer, which is the whole reason chevrons were decode-only. This is the
    # file the return path reads, standing to a chevron as `COLLISION_DATA`
    # stands to a collision sector.
    #
    # **A refused static half is a report, never an abort**, the same rule the
    # texture branch above already follows: a Generation 0 `.pss` declines its
    # own magic, and raising here would cost a Burnout 1 track its whole
    # bundle for the sake of a subsystem it does not have.
    if static is not None:
        try:
            chevron_data = _chevron_document(static_blob, static)
        except Exception as exc:                       # pragma: no cover
            unavailable["chevrons"] = (
                "this track's chevron geometry could not be read back: %s"
                % exc)
        else:
            if chevron_data is not None:
                payloads[bundle_mod.CHEVRON_DATA] = chevron_data
    payloads.update(texture_payloads)
    # **Which build these bytes came from, asked of the one owner.** The
    # exporter holds the source path and nothing else it knows — not the
    # platform, not the filename, not the directory it is writing to — can
    # separate Burnout 2 retail NTSC-U from retail PAL or from a prototype.
    # A source outside the corpus resolves to an empty ref, and `write` then
    # records the absence rather than inventing a plausible build.
    # **The log's hash key is the same relative path the manifest stores.**
    # It was `os.path.basename(psw_path)`, which reads `APTL.PSW` for four
    # distinct assets of this build — so two `.LOG` files sat side by side
    # stating a digest under one name and a reader could not tell which was
    # which. One owner for the spelling, and it is `bundle.source_ref`.
    _ref = bundle_mod.source_ref(psw_path) or {}
    return bundle_mod.write(outdir, doc, glb, payloads=payloads,
                            identity=buildid.ref_for_asset(psw_path),
                            source_file=psw_path,
                            log_sections=_log_sections(doc, psw_path),
                            log_limitations=_log_limitations(doc),
                            log_source_hashes={
                                _ref.get("path")
                                or os.path.basename(psw_path):
                                    _ref.get("sha256")
                                    or assetlog.digest_of(psw_path)})


# ---------------------------------------------------------------------------
# The B2 track's own sections of the companion report
# ---------------------------------------------------------------------------
# **These are asset-specific and they live here, not in `model.assetlog`.** A
# gameplay layer, a game mode and a camera layer are Burnout concepts; the
# framework renders `Section`s and never learns what one is. A vehicle or a
# texture contributes its own and the framework does not change.
def _mode_names():
    """`{EGameMode value: enumerator}`, or `{}` if no image states them.

    Deliberately best-effort: the report is better with the names and must
    still be produced without them, so a corpus that cannot be read here
    degrades to bare numbers instead of failing the export.
    """
    try:
        from ..model import enums as enums_mod
        from ..bin import elf as elf_mod
        from ..core import title as title_mod
        for build in ("Burnout 2 (Prototype) (NTSC-U) (2002-08-05) (PS2)",):
            p = os.path.join(title_mod.corpus_root(), build, "SLUS_204.97")
            if os.path.isfile(p):
                with open(p, "rb") as fh:
                    image = elf_mod.Elf(fh.read())
                return dict(enums_mod.recover(image).members("EGameMode"))
    except Exception:                                           # noqa: BLE001
        pass
    return {}


def _mode_list(values, names):
    out = []
    for v in values or ():
        if isinstance(v, int):
            # **`6=eGAMEMODE_X`, not `6 eGAMEMODE_X`.** The space made the
            # pair two words, and a 38-character enumerator does not fit
            # beside three other columns in 78, so the wrap split the value
            # from its name and left a bare `6` reading as though it belonged
            # to the enumerator on the line above. One token cannot be split,
            # so it prints long instead — the same rule the sha256 in the
            # header already follows, for the same reason.
            out.append("%d=%s" % (v, names[v]) if names.get(v) else str(v))
        else:
            out.append(str(v))
    # **One consumer per line, because a mode value and its enumerator are one
    # unit.** Comma-joined, the report's word wrap broke between `6` and
    # `eGAMEMODE_ONEPLAYERCHAMPIONSHIPFACEOFF`, leaving a bare number at the
    # end of one line and a bare name at the start of the next — which reads
    # as the number belonging to the enumerator above it.
    return "\n".join(out)


def _log_sections(doc, psw_path):
    """Everything a modder needs to know about *this track's* gameplay."""
    names = _mode_names()
    out = []

    layer = doc.get("gameplay_layer") or {}
    present = doc.get("gameplay_layers_present") or []
    if layer:
        rows = [["gameplay layer", layer.get("layer")],
                ["game mode (EGameModeUniqueTypes)", layer.get("mode")],
                ["Criterion's name", layer.get("enumerator") or ""],
                ["source file",
                 (doc.get("logical") or {}).get("source_file") or ""]]
        if layer.get("consumer_modes"):
            rows.append(["read by these EGameMode values",
                         _mode_list(layer["consumer_modes"], names)])
        out.append(assetlog.Section(
            "Which gameplay layer this bundle holds",
            rows=rows, columns=["", ""],
            note="A Burnout 2 track stores its gameplay once per GAME MODE, "
                 "in files named <track><layer>_<zone>.bgd. The digit is "
                 "EGameModeUniqueTypes + 1, so the layer IS a mode. This "
                 "bundle holds exactly one of them: every trigger, lane, "
                 "traffic generator, hotspot and traffic light below belongs "
                 "to it and to no other layer."))

    if present:
        rows = []
        for entry in present:
            got = entry.get("layer")
            rows.append([
                got, entry.get("label") or "",
                "IN THIS BUNDLE" if got == layer.get("layer")
                else "on the disc, not exported",
                _mode_list(entry.get("consumer_modes"), names)])
        out.append(assetlog.Section(
            "The other gameplay layers this track ships",
            rows=rows,
            columns=["layer", "mode", "in this bundle?", "read by"],
            note="Editing this bundle changes ONLY the layer marked IN THIS "
                 "BUNDLE. The others are separate files on the disc. Some of "
                 "them may hold records byte-identical to this layer's — "
                 "that is duplication, not sharing, and an edit here does NOT "
                 "reach them."))

    cameras = doc.get("cameras") or []
    if cameras:
        # **A camera layer's consumer set is the point, not its label.** The
        # table used to print one name per layer, which reads as though a
        # layer belonged to one mode; `CReplayCameraData::Setup` sends three
        # different modes to layer 1 and two to layer 2, and a modder editing
        # "the crash cameras" is editing what two modes see.
        rows = []
        for c in cameras:
            read_by = _mode_list(
                gamemode.modes_using_camera_layer(c.get("layer")), names)
            # **An empty cell is not an answer.** Layer 1 has no *proven*
            # consumer and 176 cameras in it; a blank there reads as "nothing
            # in the game uses this file", which is the opposite of what the
            # note above says.
            rows.append([c.get("layer"), c.get("mode") or "",
                         len(c.get("cameras") or []),
                         read_by or "unsettled — see the note above"])
        out.append(assetlog.Section(
            "Replay camera layers", rows=rows,
            columns=["camera layer", "mode", "cameras", "read by"],
            note="**A camera layer is NOT a gameplay layer.** Camera layers "
                 "come from <track>_<n>.bcd and are chosen by a different "
                 "enum (EGameMode, 22 values) through a different function "
                 "(CReplayCameraData::Setup). Camera layer 2 is Crash; "
                 "gameplay layer 2 is Custom Series. They are different "
                 "things and one is never derived from the other — "
                 "eGAMEMODE_TURNBASEDGAME reads gameplay layer 5 and camera "
                 "layer 0. Each camera layer is its own file, so editing one "
                 "cannot affect another; measured across 30 retail tracks, "
                 "no camera record is byte-identical between any two layers."
                 "\n\nUnsettled: %s. Here, %s — so they are listed under no "
                 "layer rather than under a layer this project cannot prove."
                 % (_mode_list(gamemode.modes_with_unresolved_camera_layer(),
                               names).replace("\n", ", "),
                    gamemode.CAMERA_LAYER_UNRESOLVED_WHY)))

    out.append(assetlog.Section(
        "If you edit this, what changes in the game?",
        rows=[
            ["gameplay objects (triggers, lanes, traffic, hotspots, "
             "traffic lights, checkpoints, start grid)",
             "the one .bgd above, and every game mode that reads it"],
            ["replay cameras",
             "the one .bcd layer they came from, and every mode reading it"],
            ["world geometry, collision, scenery, props, instances, coronas",
             "EVERY mode on this track — one .psw/.pss serves them all"],
            ["collision, again",
             "and NOT the two-player world: <track>.p2w is a separate file "
             "carrying the same collision bytes, and this pipeline does not "
             "write it"],
        ],
        columns=["if you change", "you change"],
        note="This is the question the report exists to answer. The first two "
             "rows are mode-specific; the third is shared by the whole "
             "track."))
    return out


def _log_limitations(doc):
    """The remaining limitations, as a modder meets them."""
    out = [
        ("gameplay layer scope",
         "This bundle holds only the gameplay layer named above. Open each "
         "other layer as its own bundle. Apply writes supported edits to "
         "that layer; unsupported fields and count changes are refused."),
        ("partial authorability",
         "The resource table's writable state means a guarded writer exists "
         "for at least one edit. It does not mean every field or count change "
         "is supported. Apply refuses edits it cannot write."),
        ("two-player world",
         "Shared collision and world edits are checked against <track>.p2w "
         "and written to its matching units when the builds still agree; "
         "divergence is refused."),
        ("world render geometry",
         "The guarded Generation 1 writer can rebuild supported streamed "
         "meshes, including face count changes. Unsupported layouts and "
         "placements are refused."),
        ("coincident faces on thin signs",
         "Some signs and advertisements are authored as two opposed faces "
         "in the same place. That is how Criterion made them and it is not "
         "a defect; enable Viewport Shading > Backface Culling to see each "
         "surface once."),
    ]
    if not (doc.get("cameras") or []):
        out.append(("replay cameras",
                    "This track ships none the SDK could read."))
    return out


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 2:
        print(__doc__)
        return 2
    doc = build(argv[0], argv[1])
    print("wrote %s" % argv[1])
    print()
    for line in bundle_mod.report_lines(doc):
        print(line)
    return 0




# ---------------------------------------------------------------------------
# Generation 2/3
# ---------------------------------------------------------------------------
def _env_info(info):
    """One `CB4EnvironmentInfo` as plain data, field names intact."""
    from ..model import enviro as enviro_mod
    out = {"fog_colour": [round(v, 4) for v in info.colour]}
    for name in enviro_mod.INFO_FIELDS:
        out[name] = round(getattr(info, name), 4)
    return out


def _gen2_environment(streamed_path):
    """The light and the air of the sibling `ENVIRO.DAT`, for `logical`. A
    step of its own: the front end's room has them and no `GAMEDATA.BGD`."""
    from ..core import trackasset
    from ..model import enviro as enviro_mod
    path = trackasset._sibling_named(streamed_path, "ENVIRO.DAT")
    if not path:
        return {}
    try:
        env = enviro_mod.solve(_read(path))
    except enviro_mod.EnviroError as exc:
        return {"environment_unavailable": str(exc)[:120]}
    return {"environment": {
        "time_of_day": env.time_of_day,
        "sun_colour": [round(v, 4) for v in env.sun[:3]],
        "specular_colour": [round(v, 4) for v in env.specular[:3]],
        "sun_direction": [round(v, 5) for v in env.direction[:3]],
        "corona_radius": round(env.corona_radius, 4),
        "interpolated": env.bracketed,
        "minimum": _env_info(env.minimum),
        "maximum": _env_info(env.maximum),
    }}


def _gen2_gameplay(streamed_path):
    """`(logical, unavailable_entry_or_None)` for a Generation 2/3 track.

    **The keys are Generation 1's where the meaning is the same**, so the
    Blender add-on draws a Generation 3 start grid with the code that draws a
    Generation 1 one and nothing had to learn a second vocabulary. Where the
    meaning is *not* the same it gets its own list rather than being forced
    into a key that would misname it: an AI corner is not a trigger group.

    Every position comes from `model.gameplay`, which reads them through the
    member `CB4GameData::Prepare` reads them through. Nothing here opens a
    container.
    """
    from ..core import trackasset
    from ..model import cameramovie as cameramovie_mod
    from ..model import gamedata as gamedata_mod
    from ..model import gameplay as gameplay_mod
    from ..model import props as props_mod

    # `_sibling_named` matches case-insensitively by *reading* the directory,
    # which is what the Xbox and PSP trees need — their files are `Gamedata.bgd`
    # -- and what composing a name and calling `os.path.isfile` gets wrong on a
    # case-sensitive host.
    path = trackasset._sibling_named(streamed_path, "GAMEDATA.BGD")
    if not path:
        return {}, bundle_mod.unavailable_entry(
            "No GAMEDATA.BGD was found beside this track, so none of its "
            "gameplay objects could be read.", bundle_mod.UNAVAILABLE)
    try:
        g = gamedata_mod.solve(_read(path))
    except gamedata_mod.GameDataError as exc:
        return {}, bundle_mod.unavailable_entry(
            "GAMEDATA.BGD beside this track did not read: %s" % exc,
            bundle_mod.UNAVAILABLE)

    read = gameplay_mod.read(g, g.stages[0] if g.stages else None)
    logical = {"start_grid": [], "trigger_groups": [], "traffic_lights": [],
               "gameplay_layers": [], "nodes": [], "lanes": {}}
    # **The lanes come out in Generation 1's shape, on purpose.** A Generation
    # 2/3 lane is built the same way — a rung names the road's left and right
    # edge and the center line is their midpoint, which `mrWidth` corroborates
    # by equaling the distance between them — so the Blender add-on draws a
    # Revenge racing line with the code that draws a Burnout 2 one, and the
    # discontinuity split that keeps a lane from spiking across the map is
    # inherited rather than rewritten.
    for name, section in (("ai", read.section("AILanesData")),
                          ("traffic", read.section("TrafficLanesData"))):
        if section is None:
            continue
        pool = gameplay_mod.nodes(g.blob, g.endian, section)
        if name == "ai" and pool:
            logical["nodes"] = [[round(v, 3) for v in p] for p in pool]
        rows = []
        for lane in gameplay_mod.lanes(g.blob, g.endian, section, pool):
            centre = [[round(v, 4) for v in p] for p in lane.points]
            rows.append({
                "index": lane.index,
                "looped": lane.looped,
                "num_segments": lane.segments,
                "centre": centre,
                "breaks": _break_indices(centre),
                "runs": _split_at_discontinuities(centre),
            })
        if rows:
            logical["lanes"][name] = rows
    triggers = 0
    for layer in read.layers:
        rows = read.records(layer, g.blob, g.endian)
        points = []
        for row in rows:
            p = gameplay_mod.position(layer.record, row)
            if p is not None:
                points.append([round(v, 3) for v in p])
        if layer.name == "start positions":
            for i, row in enumerate(rows):
                m = row.get("mMatrix") or ()
                if len(m) >= 16:
                    logical["start_grid"].append({
                        "position": [round(v, 3) for v in m[12:15]],
                        # `CGtMatrix3x4.mAt` — the forward axis, at +32.
                        "direction": [round(v, 3) for v in m[8:11]],
                        "stream_unit": row.get("mnStreamUnitIndex"),
                        "ai_lane": row.get("mnAILaneIndex"),
                        "ai_lane_segment": row.get("mnAILaneSegmentIndex")})
        elif layer.record in ("CB4PlanarTriggerStruct",
                              "CBoPlanarTriggerStruct",
                              "CBoBloomTriggerStruct"):
            kind = ("checkpoint" if "checkpoint" in layer.name
                    else layer.name.rstrip("s"))
            for row in rows:
                sphere = row.get("mSphere") or (0, 0, 0, 0)
                logical["trigger_groups"].append({
                    "index": triggers, "kind": kind,
                    "position": [round(v, 3) for v in sphere[:3]],
                    "radius": round(sphere[3], 3),
                    "record": layer.record, "declared_by": layer.owner})
                triggers += 1
        elif layer.name == "traffic-light coronas":
            for i, row in enumerate(rows):
                pos = row.get("mPos") or (0, 0, 0, 0)
                logical["traffic_lights"].append({
                    "index": i, "position": [round(v, 3) for v in pos[:3]],
                    "group_index": None})
        if points and layer.name not in ("start positions",
                                         "traffic-light coronas") \
                and layer.record not in ("CB4PlanarTriggerStruct",
                                         "CBoPlanarTriggerStruct",
                                         "CBoBloomTriggerStruct"):
            logical["gameplay_layers"].append(
                {"name": layer.name, "record": layer.record,
                 "declared_by": layer.owner, "count": layer.count,
                 "points": points})
    # A layer with no position is still part of the gameplay world and is
    # reported with its count, so a reader can tell "there are 94 traffic
    # lanes and none of them is a place" from "there are no traffic lanes".
    # -- props, from the sibling PROPINST.DAT ------------------------------
    # A prop carries no transform of its own: `CB4PropInstance` names a
    # `CB4InstanceData` by index, and that record is a matrix with the
    # per-instance color in the fourth component of each row. Both travel.
    prop_path = trackasset._sibling_named(streamed_path, "PROPINST.DAT")
    if prop_path:
        try:
            data = props_mod.solve(_read(prop_path))
        except props_mod.PropError as exc:
            logical["props_unavailable"] = str(exc)[:120]
        else:
            logical["props"] = [
                {"index": p.index, "type": p.type_index, "state": p.state,
                 "position": [round(v, 4) for v in p.position],
                 "colour": [round(v, 4) for v in p.colour],
                 "matrix": [round(v, 5) for v in
                            (data.matrix(p.matrix_index) or ())]}
                for p in data.props() if p.position is not None]
            logical["prop_sets"] = [
                {"index": s.index, "first": s.start, "count": s.count}
                for s in data.sets()]

    # **Replay cameras.** One entry per reel, carrying its trigger type and
    # its key frames — position, orientation and field of view. The trigger
    # itself contributes only `type` and `number`, because measured over the
    # whole corpus a Generation 2/3 trigger's position and radius are zero on
    # all 11,338 of them; exporting an all-zero `x, y, z` would put a camera
    # volume at the world origin in Blender and invite somebody to move it.
    from ..codecs import bgdstage as bgdstage_mod
    movie = bgdstage_mod.camera_movie(g)
    if movie is None:
        logical["replay_cameras_unavailable"] = (
            "this track's GAMEDATA.BGD declares no CameraData section "
            "carrying a CB4CameraMovie")
    else:
        reels = []
        for trig in movie.triggers:
            reel = movie.reel_of(trig)
            if reel is None:
                continue
            frames = movie.key_frames_of(reel)
            reels.append({
                "trigger_type": trig.type_name or trig.type_id,
                "trigger_number": trig.reel_number,
                "reel": reel.index,
                "key_frames": [{
                    "time": round(f.start_time, 4),
                    "position": [round(f.x, 3), round(f.y, 3),
                                 round(f.z, 3)],
                    "rotation": ([round(v, 5) for v in
                                  cameramovie_mod.unpack_quat(f.quat)]
                                 if cameramovie_mod.unpack_quat(f.quat)
                                 else None),
                    "fov": f.fov,
                } for f in frames],
            })
        logical["replay_cameras"] = reels

    logical["layer_counts"] = dict((x.name, x.count) for x in read.layers)
    logical["sections_not_read"] = dict(read.refusals)
    drawn = sum(len(x["points"]) for x in logical["gameplay_layers"])
    drawn += len(logical["start_grid"]) + len(logical["trigger_groups"])
    drawn += len(logical["traffic_lights"]) + len(logical["nodes"])
    drawn += sum(len(v) for v in logical["lanes"].values())
    drawn += len(logical.get("props") or ())
    if not drawn:
        return logical, bundle_mod.unavailable_entry(
            "This track's GAMEDATA.BGD reads, and none of its gameplay "
            "records carries a position.", bundle_mod.UNAVAILABLE)
    return logical, None


def build_gen2(streamed_path, outdir):
    """Write a Generation 2/3 track bundle. Returns the same summary dict.

    **A second builder, not a second traversal.** Every piece comes from the
    producer that already owns it: the scene from
    `knowledge.resolve.gen2_textured_scene` — the exact call the Explorer's 3D
    view makes, material names and all — the rasters from the same
    `preview.ImageTrack` list the Image tab renders, the PNGs from
    `model.textureedit.project`, the container from `model.bundle`. This
    function contributes the *manifest*, and nothing here reads a container
    layout: it never opens `STATIC.DAT` itself and does not know a PVS exists.

    **Why it is separate from `build()` rather than a branch inside it.**
    `build()` is 470 lines about how a `.psw` finds its four companions, which
    gameplay layer a bundle carries and how a lane splits at a discontinuity.
    A Generation 2/3 track has none of those files: its gameplay lives in a
    `GAMEDATA.BGD` whose records `model.gamedata` reads as a *directory* rather
    than as the typed rows `model.track` supplies, and its collision is a KD
    tree rather than an `RpCollBSPTree`. Branching would have put five
    `if generation` tests through a function whose every line assumes the other
    shape. What the two share is the projection, and they share it by calling
    it.

    **What is missing is declared, never omitted.** Gameplay objects, collision
    and replay cameras each get an `unavailable` entry naming the reason, which
    is what `model.bundle.subsystems()` renders and what stops a reader
    mistaking an unread subsystem for an empty track.
    """
    from ..codecs import base as codec_base
    from ..codecs import gen2streamed as gen2streamed_mod
    from ..core import trackasset
    from ..knowledge import (filepictures, materialstates, stillscene,
                             resolve as resolve_mod)
    from ..model import gltf as gltf_mod, export as export_mod

    verdict = trackasset.classify(streamed_path)
    if not verdict:
        raise ValueError(verdict.reason)

    folder = os.path.dirname(os.path.abspath(streamed_path))
    # A Generation 2/3 track is named by its folder — `K1_V1`, `C2_V1` — not
    # by its file, because every track's files have the same two names.
    #
    # **Asked of `model.bundle` rather than derived here.** This function had
    # the rule right and `tools.viewport`, which names the *directory* the
    # bundle is written into, did not — so a user got `STREAMED.srcasset`
    # containing a manifest that said `K1_V1`. One owner means the folder and
    # the manifest cannot disagree again; a test asserts they match.
    stem = bundle_mod.asset_name_for(streamed_path, fallback="track")
    blob = _read(streamed_path)
    codec = codec_base.get_codec("gen2streamed")
    world = (codec.parse(blob, codec_base.Context(source=streamed_path))
             if blob else resolve_mod.gen2_room_world(streamed_path))
    scene, images, blended = resolve_mod.gen2_textured_scene(
        streamed_path, world, codec)
    # **The bundle gets the engine's own blend decision**, so a viewer that
    # honors `alphaMode` draws the 7.18% of transparent world the game draws
    # transparent — and nothing else.
    # **The rasters must be handed to the writer, not merely written beside
    # it.** `textures/` in the bundle is the *editable* copy; the glTF needs
    # its own embedded images or every material exports with no
    # `baseColorTexture` and every surface is white. Every other projection in
    # the SDK passes this and this one did not, which is the whole of why a
    # Generation 2/3 track opened in Blender as an untextured gray city while
    # its Image tab listed 118 decoded rasters.
    #
    # Keyed by label because that is what `Mesh.materials` carries — the same
    # join `resolve.gen2_track_textures` made when it named them.
    pictures = dict((t.label, t) for t in images)
    declared = dict((name, (gltf_mod.alpha_mode(
        pictures.get(name), engine_blends=name in blended), None))
        for name in pictures)
    if isinstance(blended, dict):
        declared.update(blended)
    # Before the split, so a far copy's material is named with the rest.
    resolve_mod.set_far_copies_apart(scene, world)
    scene.material_alpha = declared
    materialstates.hold_edges(scene)
    blend = materialstates.split(scene, pictures, declared)
    stillscene.state_ground(scene, pictures, blend)
    grounds = filepictures.state_ground(scene, pictures, brighten=True)
    shapes = materialstates.shapes(pictures, declared)
    glb = gltf_mod.glb_bytes(scene, textures=pictures,
                             source_name=stem, blended=declared, blend=blend,
                             overbright=True)

    unavailable = {}
    # **View-only, and the reason is the true one.** These rasters decode and
    # `model.pixels` re-encodes PS2 rasters byte-exact; what does not exist is
    # a writer for `STATIC.DAT`. Saying "no encoder" would send a reader
    # looking for something already written — the correction `build()` had to
    # make for Generation 0's streamed arena, in the same words.
    texture_payloads, texture_index = textureedit.project(
        {}, view_only=images,
        reason="this raster decodes and re-encodes exactly; what the SDK has "
               "no writer for is STATIC.DAT itself, so this PNG is a picture "
               "of the texture rather than the texture")
    if not images:
        unavailable["textures"] = bundle_mod.unavailable_entry(
            "No STATIC.DAT was found beside this track, so none of its "
            "rasters could be read.", bundle_mod.UNAVAILABLE)
    if not scene.meshes:
        unavailable["geometry"] = bundle_mod.unavailable_entry(
            "This track's render payload is not a PlayStation 2 DMA chain, so "
            "the SDK decodes no geometry from it.", bundle_mod.UNSUPPORTED)
    # **The gameplay objects are read now, and this used to say they were
    # not.** The entry stood while `GAMEDATA.BGD` was a stage and section
    # directory; `model.gameplay` recovered the section roots from
    # `CB4GameData::Prepare`, so the sentence became false and the bundle went
    # on declaring it — which is the `unavailable` contract failing in the
    # more expensive direction, telling a user that data is absent when the
    # SDK holds it.
    logical, gameplay_note = _gen2_gameplay(streamed_path)
    logical.update(_gen2_environment(streamed_path))
    if gameplay_note:
        unavailable["gameplay objects"] = gameplay_note
    # **This entry cited T287 as open and T287 closed on 2026-08-09.** The
    # reader exists (`model.gen2collision`), and its output is already in this
    # bundle: collision arrives inside `geometry.glb` as a hidden non-render
    # role — 68 meshes and 46,418 triangles on Dominator `RK/21_V1`. Saying
    # "unavailable" over data the bundle ships is the same defect the replay
    # cameras had, and it is why `COLLISION_CAPABILITY.md` exists.
    #
    # Derived, and it says *where* the collision is rather than merely that it
    # is present — a reader looking for `collision.glb` will not find one.
    collision_meshes = sum(
        1 for _i, _x, label in scene.placements()
        if gltf_mod._role(label or "") == "collision")
    if collision_meshes:
        unavailable["collision"] = bundle_mod.unavailable_entry(
            "read and included: %d collision meshes are inside geometry.glb "
            "as the hidden `collision` role, not in a separate collision.glb. "
            "Decoded and drawable; not editable, not repackable and not "
            "regenerable."
            % collision_meshes, bundle_mod.EXPORTED)
    else:
        unavailable["collision"] = bundle_mod.unavailable_entry(
            "this track's CB4StaticTrackData.mpKDTree resolves to no "
            "CGtCollisionKDTree this reader can walk.",
            bundle_mod.UNAVAILABLE)
    # **This entry used to be unconditional and it had gone stale**, in the
    # same way and for the same reason the gameplay entry above it did: it was
    # written while the `CameraData` section was unread (T288), the section was
    # then read, and the bundle went on declaring the cameras absent *while
    # carrying them* in `logical["replay_cameras"]`. A bundle that says a
    # subsystem is unavailable and ships it is worse than one that says
    # nothing — the `unavailable` contract exists so a reader can trust the
    # absence, and `model.bundle.subsystems()` renders this sentence verbatim.
    #
    # Now derived from what was actually read, which is the only form that
    # cannot go stale again.
    if not logical.get("replay_cameras"):
        unavailable["replay cameras"] = bundle_mod.unavailable_entry(
            logical.get("replay_cameras_unavailable")
            or "this track's GAMEDATA.BGD declares no CameraData section "
               "carrying a CB4CameraMovie",
            bundle_mod.UNAVAILABLE)

    roles = world.roles()
    doc = {
        "kind": "track",
        "name": stem.upper(),
        "track": stem.upper(),
        "projected_from": "ps2",
        "source": os.path.basename(streamed_path),
        "materials": export_mod.material_names(scene),
        # **Which roles are not the drawn world, carried so the importer can
        # act on it.** The collision shell follows the road surface exactly,
        # so once it is placed correctly it is coplanar with every road decal
        # and z-fights them out of view — the newly decoded layer erasing the
        # older one, which is precisely what this bundle must not do. The
        # label travels in the manifest for the same reason `bundle.label_for`
        # does: the add-on is copied out of the checkout and cannot import
        # `srcsdk`, so a restated list here would go stale silently.
        "non_render_roles": list(gen2streamed_mod.NON_RENDER_ROLES)
        + [resolve_mod.FAR_COPY],
        # **The alpha decision, carried per material.** The add-on cannot
        # import `srcsdk` and Blender's own glTF importer maps `alphaMode`
        # differently across versions — 4.2 removed `blend_method` and
        # `alpha_threshold` for EEVEE Next — so an importer that *inherits*
        # the mapping is trusting a moving target. This is the same decision
        # `gltf.alpha_mode` writes into the glTF, stated once more where the
        # add-on can act on it deterministically.
        "material_alpha": dict((name, mode) for name, (mode, _cut)
                               in sorted(declared.items())),
        "material_blend": blend,
        "cutout_shapes": shapes,
        "material_ground": grounds,
        "counts": {
            "meshes": len(scene.meshes),
            # **A Generation 2/3 track is mostly instanced, so a mesh count
            # understates it by an order of magnitude** — one mesh drawn many
            # times is the whole point of `CB4InstanceManager`. The Generation
            # 0/1 manifest has carried `placements` since the resident half
            # landed and this one did not, so the two bundles answered "how
            # much is drawn?" differently for no reason.
            "placements": len(scene.placements()),
            "triangles": sum(len(m.triangles) for m in scene.meshes),
            "materials": len(export_mod.material_names(scene)),
            "textures": len(texture_index),
            "textures_editable": sum(1 for e in texture_index
                                     if e["editable"]),
            "streaming_units": len(world.offsets),
            "streaming_hulls": len(world.hull_pairs()),
            # Collision rides inside `geometry.glb` as a hidden role here
            # rather than in its own file, and the manifest said so in prose
            # while carrying no number a reader could check it against.
            "collision_meshes": collision_meshes,
        },
        # **The roles the scene graph already knows.** A bundle that carried
        # geometry and not what each unit *is* would throw away the
        # classification the Explorer shows beside it.
        "streamed_units": [
            {"unit": i, "role": world.classify(i)[0],
             "hull": world._raw_unit(i).hull_id,
             "meshes": world._raw_unit(i).n_meshes,
             "drawn": world.classify(i)[0] != gen2track.Unit.LOD_COLLISION}
            for i in range(len(world.offsets))],
        "unit_roles": dict((role, n) for role, n in roles.items()),
        "logical": logical,
        bundle_mod.TEXTURE_INDEX: texture_index,
        "unavailable": unavailable,
    }
    doc["counts"]["start_grid"] = len(logical.get("start_grid") or ())
    doc["counts"]["trigger_groups"] = len(logical.get("trigger_groups") or ())
    doc["counts"]["traffic_lights"] = len(logical.get("traffic_lights") or ())
    doc["counts"]["gameplay_layers"] = len(
        logical.get("gameplay_layers") or ())
    doc["counts"]["nodes"] = len(logical.get("nodes") or ())
    doc["counts"]["lanes"] = sum(len(v) for v in
                                 (logical.get("lanes") or {}).values())
    doc["counts"]["props"] = len(logical.get("props") or ())
    # **Counted so the importer can be checked against the exporter.** E7's
    # verification is "every exported reel becomes a Blender camera and no key
    # frame is lost"; that needs both numbers stated by the side that produced
    # them rather than recomputed by the side under test.
    reels = logical.get("replay_cameras") or ()
    doc["counts"]["camera_reels"] = len(reels)
    doc["counts"]["camera_key_frames"] = sum(
        len(r.get("key_frames") or ()) for r in reels)
    # Same join as the Generation 0/1 exporter above, and it matters more here:
    # a Generation 2/3 bundle is the *source* side of the only cross-title
    # migration this project has measured, so a bundle that cannot name its
    # build cannot be offered to the compatibility gate at all.
    return bundle_mod.write(outdir, doc, glb, payloads=texture_payloads,
                            identity=buildid.ref_for_asset(streamed_path),
                            source_file=streamed_path)




def _b1xbox_gameplay(world_path, stem, unavailable):
    """`(logical, cameras)` from the `.sgd` files beside a Burnout 1 Xbox world.

    The same readers `logical_document` uses for the PlayStation 2 track: the
    two platforms' `.sgd` are one format, and the Xbox build adds the `.sid`
    that names its records.
    """
    logical = {"trigger_groups": [], "traffic_lights": [], "hotspots": [],
               "lanes": {}, "nodes": [], "start_grid": [], "files": [],
               "checkpoints": []}
    layers, reels = [], []
    for path in _sibling_files(world_path, stem, ".sgd"):
        (reels if _is_camera_reel(path) else layers).append(path)
    if layers:
        _legacy(layers, DEFAULT_LAYER, logical, unavailable)
    else:
        unavailable["gameplay"] = bundle_mod.unavailable_entry(
            "No .sgd sits beside this world, so there are no lanes, triggers, "
            "or start grid to place.", bundle_mod.EMPTY)
    cameras = _reel_cameras(reels, logical, unavailable) if reels else []
    return logical, list(cameras)


def build_b1xbox(world_path, outdir):
    """Project a whole Burnout 1 Xbox track for viewing.

    `knowledge.b1xboxtrack.track_scene` composes it, the call the window makes,
    so both show one track. The collision goes in as the hidden role it is, and
    the gameplay files through the readers the PlayStation 2 track uses. The
    Xbox world and collision readers have no native writers, and the bundle
    says so.
    """
    from ..codecs import b1xbox
    from ..core import trackasset
    from ..knowledge import (b1xboxtrack, filepictures, materialstates, stillscene,
                             resolve as resolve_mod)
    from ..model import export as export_mod, gltf as gltf_mod

    verdict = trackasset.classify(world_path)
    if not verdict:
        raise ValueError(verdict.reason)
    world = b1xbox.parse_xbw(_read(world_path))
    stem = os.path.splitext(os.path.basename(world_path))[0]
    track = b1xboxtrack.track_scene(world_path, world, stem)
    scene, images = track.scene, {t.label: t for t in track.images}
    unavailable = {
        "native writing": bundle_mod.unavailable_entry(
            "The .xbw and .hit codecs read these files but have no native "
            "encoder; this is a view-only bundle.", bundle_mod.UNAVAILABLE),
    }
    for subject, why in track.notes.items():
        unavailable[subject] = bundle_mod.unavailable_entry(
            why, bundle_mod.EXPORTED if images and subject == "chevrons"
            and "shown" in why else bundle_mod.UNAVAILABLE)
    logical, cameras = _b1xbox_gameplay(world_path, stem, unavailable)
    if scene.environment:
        logical["environment"] = scene.environment
    drawn = len(scene.meshes)
    resident = [i for i in range(len(scene.placements()))
                if (scene.mesh_extras_for(i) or {}).get("srcsdk.object_role")]
    hit_path = _named_sibling(world_path, ".hit")
    collision_meshes = 0
    if hit_path:
        collision = b1xbox.parse_hit(_read(hit_path))
        if len(collision.units) != len(world.units):
            raise ValueError("%s has %d units; %s has %d"
                             % (os.path.basename(world_path), len(world.units),
                                os.path.basename(hit_path), len(collision.units)))
        collision_scene = b1xbox.hit_scene(collision)
        collision_meshes = len(collision_scene.meshes)
        scene.absorb(collision_scene)
        unavailable["collision"] = bundle_mod.unavailable_entry(
            "read and included: %d .hit collision meshes are inside "
            "geometry.glb as the hidden collision role; view-only."
            % collision_meshes, bundle_mod.EXPORTED)
    else:
        unavailable["collision"] = bundle_mod.unavailable_entry(
            "No matching .hit sits beside this .xbw world.",
            bundle_mod.UNAVAILABLE)
    texture_payloads, texture_index = textureedit.project(
        {}, view_only=track.images,
        reason={None: "this platform's rasters decode and this bundle has no "
                      "writer for them, so this PNG is a picture of the "
                      "texture rather than the texture"})
    resolve_mod.set_far_copies_apart(scene, world)
    materialstates.settle(images, scene.material_alpha)
    materialstates.hold_edges(scene)
    blend = materialstates.split(scene, images, scene.material_alpha)
    stillscene.state_ground(scene, images, blend)
    grounds = filepictures.state_ground(scene, images)
    shapes = materialstates.shapes(images, scene.material_alpha)
    materials = export_mod.material_names(scene)
    doc = {
        "kind": "track", "name": stem.upper(), "track": stem.upper(),
        "light": LIGHT_AS_STORED, **_see_through(scene),
        "projected_from": "xbox", "source": os.path.basename(world_path),
        "world_generation": "gen0",
        "gameplay_layer": _layer_field(DEFAULT_LAYER, logical),
        "gameplay_layers_present": [],
        "materials": materials,
        "material_alpha": dict((label, mode) for label, (mode, _cut)
                               in sorted(scene.material_alpha.items())),
        "material_blend": blend,
        "cutout_shapes": shapes,
        "material_ground": grounds,
        "non_render_roles": ["collision"]
        + list(resolve_mod.RESIDENT_NON_RENDER_ROLES)
        + [resolve_mod.FAR_COPY],
        "resident_layout": resolve_mod.resident_layout(),
        "counts": {"meshes": len(scene.meshes),
                   "placements": len(scene.placements()),
                   "resident_placements": len(resident),
                   "triangles": sum(len(m.triangles) for m in scene.meshes),
                   "render_meshes": drawn,
                   "materials": len(materials), "textures": len(texture_index),
                   "textures_editable": 0,
                   "nodes": len(logical["nodes"]),
                   "start_grid": len(logical["start_grid"]),
                   "lanes": sum(len(v) for v in logical["lanes"].values()),
                   "replay_cameras": sum(len(c["cameras"]) for c in cameras),
                   "streaming_units": len(world.units),
                   "collision_meshes": collision_meshes},
        "cameras": cameras,
        bundle_mod.TEXTURE_INDEX: texture_index,
        "logical": logical,
        "unavailable": unavailable,
    }
    return bundle_mod.write(
        outdir, doc, gltf_mod.glb_bytes(scene, textures=images,
                                        source_name=stem,
                                        blended=scene.material_alpha,
                                        blend=blend, overbright=True),
        payloads=texture_payloads,
        identity=buildid.ref_for_asset(world_path), source_file=world_path)


def _ds_logical(name, races):
    """The race layouts of a DS track as the manifest's records.

    The keys are the other titles' where the meaning is the same: the route is
    a racing line with a left and a right edge, a traffic path is a traffic
    lane. A crash has its own list, because nothing else has one.
    """
    from ..model import dsraces, dstrack

    def points(rows):
        return [[round(v, 4) for v in dstrack.from_world(*p)] for p in rows]

    def lane(index, layout, rows, **more):
        centre = points(rows)
        return dict(index=index, name=layout.title, centre=centre,
                    num_segments=max(0, len(centre) - 1), breaks=[],
                    runs=[centre], **more)

    logical = {"start_grid": [], "trigger_groups": [], "gameplay_layers": [],
               "nodes": [], "lanes": {"racing": [], "traffic": [],
                                      "camera flight": [], "second path": []}}
    for layout in races:
        route = layout.route.points
        left, right = dstrack.road_edges(route, layout.widths.points)
        rows = logical["lanes"]
        rows["racing"].append(lane(
            len(rows["racing"]), layout, route, left=points(left),
            right=points(right), looped=layout.is_race))
        for path in layout.traffic:
            rows["traffic"].append(lane(len(rows["traffic"]), layout,
                                        path.points, vehicle=path.vehicle))
        for key, one in (("camera flight", layout.flight),
                         ("second path", layout.second)):
            if one.count:
                rows[key].append(lane(len(rows[key]), layout, one.points))
        for position, direction in dsraces.start_grid(name, layout):
            logical["start_grid"].append({
                "layout": layout.title,
                "position": points([position])[0],
                "direction": [round(v, 4) for v in direction]})
        for place in layout.ends:
            logical["trigger_groups"].append({
                "index": len(logical["trigger_groups"]), "kind": "crash end",
                "layout": layout.title, "position": points([place])[0],
                "radius": round(dsraces.END_RADIUS / dstrack.UNITS_PER_METER,
                                3)})
        if layout.pickups:
            logical["gameplay_layers"].append({
                "name": "%s, pickups" % layout.title, "record": "pickup",
                "declared_by": ".ngp +0x174", "count": len(layout.pickups),
                "kinds": [kind for kind, _place in layout.pickups],
                "points": points(place for _kind, place in layout.pickups)})
    logical["lanes"] = {k: v for k, v in logical["lanes"].items() if v}
    return logical


def build_ds(world_path, outdir):
    """Project a whole Burnout Legends DS track for viewing.

    `knowledge.dstrack.track` composes it, the call the window makes, so both
    show one track. The race layouts go in as records and not as geometry. No
    file of a DS track has a writer here, and the bundle says so.
    """
    from ..core import trackasset
    from ..knowledge import dstrack as whole
    from ..knowledge import filepictures
    from ..model import export as export_mod, gltf as gltf_mod

    verdict = trackasset.classify(world_path)
    if not verdict:
        raise ValueError(verdict.reason)
    track = whole.track(world_path)
    scene = whole.without_logical(track.scene)
    images = {t.label: t for t in track.images}
    roles = collections.Counter(
        (scene.mesh_extras_for(i) or {}).get("srcsdk.object_role", "world")
        for i in range(len(scene.placements())))
    unavailable = {"native writing": bundle_mod.unavailable_entry(
        "The SDK reads the files of a DS track and has no writer for them; "
        "this is a view-only bundle.", bundle_mod.UNAVAILABLE)}
    states = {whole.LEFT_OUT: bundle_mod.OMITTED,
              whole.NOT_DRAWN[0]: bundle_mod.UNSUPPORTED}
    for subject, why in track.notes.items():
        unavailable[subject] = bundle_mod.unavailable_entry(
            why, states.get(subject, bundle_mod.UNAVAILABLE))
    if roles["collision"]:
        unavailable["collision"] = bundle_mod.unavailable_entry(
            "read and included: %d ground meshes are inside geometry.glb as "
            "the hidden collision role; view-only." % roles["collision"],
            bundle_mod.EXPORTED)
    logical = _ds_logical(track.name, track.races)
    payloads, texture_index = textureedit.project(
        {}, view_only=track.images,
        reason="this raster decodes and the SDK has no writer for a DS "
               "texture page, so this PNG is a picture of the texture rather "
               "than the texture")
    materials = export_mod.material_names(scene)
    name = track.name.upper() or bundle_mod.asset_name_for(world_path, "track")
    doc = {
        "kind": "track", "name": name, "track": name,
        "light": LIGHT_AS_STORED, **_see_through(scene),
        "projected_from": "ds", "source": os.path.basename(world_path),
        "materials": materials,
        "material_alpha": dict((label, mode) for label, (mode, _cut)
                               in sorted(scene.material_alpha.items())),
        "single_sided_materials": sorted(scene.single_sided),
        "material_ground": filepictures.state_ground(scene, images),
        "non_render_roles": ["collision", "sky"],
        "counts": {"meshes": len(scene.meshes),
                   "placements": len(scene.placements()),
                   "triangles": sum(len(m.triangles) for m in scene.meshes),
                   "world_cells": roles["world"], "props": roles["prop"],
                   "materials": len(materials), "textures": len(texture_index),
                   "textures_editable": 0,
                   "collision_meshes": roles["collision"],
                   "start_grid": len(logical["start_grid"]),
                   "trigger_groups": len(logical["trigger_groups"]),
                   "lanes": sum(len(v) for v in logical["lanes"].values())},
        bundle_mod.TEXTURE_INDEX: texture_index,
        "logical": logical,
        "unavailable": unavailable,
    }
    return bundle_mod.write(
        outdir, doc, gltf_mod.glb_bytes(scene, textures=images,
                                        source_name=name,
                                        blended=scene.material_alpha,
                                        overbright=True),
        payloads=payloads, identity=buildid.ref_for_asset(world_path),
        source_file=world_path)


def require_track_authoring(psw_path, operation, world=None):
    """Early per-file guard, including disc locators; not a writer itself."""
    from ..codecs import psw
    from ..model import gcworldmodel
    from ..core import openable
    if world is not None:
        psw.require_authorable(world, operation)
        return
    header = openable.read(psw_path, limit=4)
    if header.problem or not gcworldmodel.matches(header.blob or b''):
        return
    model = psw.PswCodec().parse(_read(psw_path), codec_base.Context(source=psw_path))
    psw.require_authorable(model, operation)


if __name__ == "__main__":
    sys.exit(main())
