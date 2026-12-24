"""srcsdk.codecs.bgdstage — the codec stages for a Generation 2/3 `.bgd`.

**Not a registered codec, deliberately.** `.bgd` has one claimant --
`codecs/bgd.py` — and registering a second would give one extension two, which
is the ambiguity `codec-claim` exists to prevent and the reason `rwaudio` is a
semantic layer under `rwstream` rather than a codec of its own. This module is
the same shape: `model.gamedata` owns the layout, `codecs.bgd` owns the
extension, and these four functions turn one into the four answers a codec must
give.

They are here rather than inside `BgdCodec` because the two families share an
extension and nothing else — no field, no header, no walk. Interleaving them
in one class would put two unrelated readers in one namespace and make every
method start with a dispatch.
"""
from ..core import outline as outline_mod
from ..core import provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..model import cameramovie as cameramovie_mod
from ..model import gamedata as gamedata_mod
from ..model import gameplay as gameplay_mod
from ..model import mesh as mesh_mod
from ..validate.framework import Checker
from ..core.counts import counted

#: The stage whose slices the byte-level views describe. A Generation 2 file
#: has no stage record (T251) and every stage shares the section, so this is
#: only ever a choice for Generation 3 — where the *sections* are stage 0's
#: slices anyway, on every file measured. Stated as a constant because "the
#: first stage" is a decision, not an obvious default.
PRIMARY_STAGE = 0


def _primary(t):
    return t.stages[PRIMARY_STAGE] if t.stages else None


def spans(codec_name, t, blob):
    """Every byte owned once: the header field by field, then the gameplay.

    **T250 is answered and the sections are no longer opaque.** Each section's
    root record and every array it declares is `own`ed at its measured extent;
    the remainder of a section is still `carry`, because a slice is a
    sector-padded allocation and the bytes past the last array are genuinely
    unclaimed. So the ledger now reports the difference between *a section
    exists here* and *these records are inside it*, which is the distinction it
    could not draw before.
    """
    led = spans_mod.SpanLedger(len(blob), codec_name)
    base = gamedata_mod.ARRAY_BASE
    led.own(0, 4, "bgd/version", grade=provenance.OBS, claim="gamedata.root",
            editability=spans_mod.IMMUTABLE,
            detail="muVersionNumber = %d" % t.version)
    led.own(4, 4, "bgd/reserved", grade=provenance.SUP, claim="gamedata.root",
            editability=spans_mod.IMMUTABLE,
            detail="0 on every Generation 3 file measured")
    led.own(base, t.slots * 8, "bgd/stage.ids", grade=provenance.OBS,
            claim="gamedata.root", editability=spans_mod.EDITABLE,
            detail="maStageDataIDs[%d], GtID" % t.slots)
    led.own(base + t.slots * 8, t.slots * 4, "bgd/stage.offsets",
            grade=provenance.OBS, claim="gamedata.directory",
            editability=spans_mod.IMMUTABLE,
            detail="manStageDataOffsets[%d]" % t.slots)
    count_at = base + t.slots * 12
    led.own(count_at, 4, "bgd/stage.count", grade=provenance.OBS,
            claim="gamedata.root", editability=spans_mod.IMMUTABLE,
            detail="mnNumStages = %d" % t.num_stages)
    led.own(count_at + 4, len(t.sections) * 4, "bgd/section.offsets",
            grade=provenance.OBS, claim="gamedata.root",
            editability=spans_mod.IMMUTABLE,
            detail=", ".join(s.name for s in t.sections))
    if t.sections:
        gap = t.sections[0].offset - t.header_size
        if gap > 0:
            led.carry(t.header_size, gap, "bgd/header.padding",
                      reason=spans_mod.NOT_MODELLED, grade=provenance.OBS,
                      claim="gamedata.root",
                      detail="to the first section's sector boundary")
    # **Every stage, not only the first.** Stages share section slices freely
    # -- two events on one track read the same traffic network — so the same
    # record is reached many times and the ledger forbids a second claim on it.
    # Collecting across stages and dropping the repeats is what makes the
    # interpreted share describe the *file* rather than one event: measured, it
    # is the difference between 1.18% and a reading that covers every slice a
    # stage names.
    owned = {}
    for stage in (t.stages or [None]):
        read = gameplay_mod.read(t, stage)
        for section in read.sections:
            rows = owned.setdefault(section.name, {})
            rows[(section.offset, gameplay_mod.SIZEOF[section.root])] = (
                "bgd/%s.root" % section.name, section.root,
                "gameplay.fixup-is-slice-relative", True)
            for x in section.layers:
                rows[(x.offset, x.count * x.stride)] = (
                    "bgd/%s.%s" % (section.name, x.record),
                    "%d x %s, from %s" % (x.count, x.record, x.owner),
                    "gameplay.section-record-strides", True)
            for b in section.blocks:
                rows[(b.offset, b.size)] = (
                    "bgd/%s.%s" % (section.name, b.record),
                    "%s, extent bounded by the next array (what "
                    "mu16SegmentCount = %d counts here is not settled)"
                    % (b.owner, b.declared),
                    "gameplay.section-record-strides", False)
    # **The camera movie, as three arrays rather than one 30 KB carry.** The
    # section table has always named `CameraData`; nothing read it, so every
    # Generation 3 `.bgd` reported 30,720 unowned bytes. The capacities are
    # compile-time constants, so the arrays are claimed at their *declared*
    # extents and the 1,604 bytes past the last one stay carried — padding is
    # not knowledge.
    movie = camera_movie(t)
    if movie is not None:
        rows = owned.setdefault("CameraData", {})
        rows[(movie.offset, cameramovie_mod.HEADER_BYTES)] = (
            "bgd/CameraData.root", "CB4CameraMovie header, version %d"
                                   % movie.version,
            "cameramovie.location", True)
        for at, stride, count, record in (
                (cameramovie_mod.TRIGGERS_AT, cameramovie_mod.TRIGGER_BYTES,
                 movie.max_triggers, "CB4CameraTrigger"),
                (cameramovie_mod.REELS_AT, cameramovie_mod.REEL_BYTES,
                 movie.max_reels, "CB4CameraReel"),
                (cameramovie_mod.KEYFRAMES_AT, cameramovie_mod.KEYFRAME_BYTES,
                 movie.max_key_frames, "CB4CameraKeyFrame")):
            rows[(movie.offset + at, stride * count)] = (
                "bgd/CameraData.%s" % record,
                "%d x %s (capacity; %d in use)"
                % (count, record,
                   len(movie.triggers) if record.endswith("Trigger")
                   else len(movie.reels) if record.endswith("Reel")
                   else len(movie.key_frames)),
                "cameramovie.capacities-are-constants", True)
    owned = dict((name, sorted((at, size) + rest
                               for (at, size), rest in rows.items()))
                 for name, rows in owned.items())
    names = gameplay_mod.section_names(len(t.sections))
    for i, s in enumerate(t.sections):
        stop = min(s.end, len(blob))
        if s.offset >= stop:
            continue
        name = names[i] if i < len(names) else s.name
        rows = sorted(owned.get(name, ()))
        end = s.offset
        for at, size, label, detail, claim, typed in rows:
            if size <= 0 or at < end or at + size > stop:
                continue
            if at > end:
                led.carry(end, at - end, "bgd/" + name,
                          reason=spans_mod.NOT_MODELLED, grade=provenance.SUP,
                          claim="gamedata.root", detail="between records")
            if typed:
                led.own(at, size, label, grade=provenance.OBS, claim=claim,
                        editability=spans_mod.EDITABLE, detail=detail)
            else:
                # An extent, not a reading. `own` would claim the SDK can
                # rebuild these bytes from a model, and it cannot: nothing here
                # knows how many records are inside.
                led.carry(at, size, label, reason=spans_mod.NOT_MODELLED,
                          grade=provenance.SUP, claim=claim, detail=detail)
            end = at + size
        if end < stop:
            led.carry(end, stop - end, "bgd/" + name,
                      reason=spans_mod.NOT_MODELLED, grade=provenance.SUP,
                      claim="gamedata.root",
                      detail=gamedata_mod.SECTION_LOADER.get(name)
                             or s.consumer or "no reader recovered yet")
    return led


def validate(codec_name, t):
    c = Checker(codec_name)
    c.error(bool(t.sections), "NO_SECTIONS",
            "the header declares no section offsets", claim="gamedata.root")
    c.error(all(a.offset <= b.offset
                for a, b in zip(t.sections, t.sections[1:])),
            "SECTIONS_UNORDERED",
            "section offsets do not ascend: %s"
            % ", ".join(str(s.offset) for s in t.sections),
            claim="gamedata.root")
    c.error(all(s.offset % gamedata_mod.SECTOR == 0 for s in t.sections),
            "SECTION_UNALIGNED",
            "a section offset is not a multiple of %d; these are seek targets "
            "for the streamer, not padding" % gamedata_mod.SECTOR,
            claim="gamedata.root")
    c.error(all(0 < s.offset <= len(t.blob) for s in t.sections),
            "SECTION_OUT_OF_FILE", "a section offset lies outside the file",
            claim="gamedata.root")
    c.error(1 <= t.num_stages <= t.slots, "STAGE_COUNT",
            "mnNumStages is %d against %d slots" % (t.num_stages, t.slots),
            claim="gamedata.root")
    c.error(all(0 < o < len(t.blob) for o in t.stage_offsets[:t.num_stages]),
            "STAGE_OUT_OF_FILE", "a used stage offset lies outside the file",
            claim="gamedata.directory")
    # A **warning**, never an error. Generation 2 has not yielded its stage
    # record, and a file that is correct for its own generation must not be
    # reported as broken because a later one is better understood — the same
    # trap as a Generation 1 oracle firing on Generation 0, which this project
    # has now hit five times.
    c.warn(t.stages is not None, "NO_STAGE_DIRECTORY",
           t.stage_note or "the stage record's shape was not solved",
           claim="gamedata.directory")
    if t.stages:
        starts = {s.offset for s in t.sections}
        hit = sum(1 for st in t.stages for x in st.sets if x.offset in starts)
        total = sum(len(st.sets) for st in t.stages)
        c.warn(hit > 0, "NO_SET_ON_A_SECTION",
               "no stage slice begins at a declared section (%d of %d)"
               % (hit, total), claim="gamedata.directory")
    _check_gameplay(c, t)
    return c.report


def _check_gameplay(c, t):
    """Checks a wrong reading of the section roots would break.

    Every one is arithmetic the *file* has to satisfy, never a shape a Burnout
    track happens to have: an array must fit its own slice, two arrays of one
    section must not overlap, and a section whose root did not read must say
    which field refused it. A refusal is an **INFO**, not a warning — a
    Burnout 3 file carrying Burnout 3's records is not defective for not
    carrying Revenge's, and that is the trap this project has now hit five
    times with a later generation's oracle.
    """
    read = gameplay_mod.read(t, _primary(t))
    for name, why in read.refusals.items():
        c.note("SECTION_ROOT_UNWITNESSED", "%s: %s" % (name, why),
               claim="gameplay.fixup-is-slice-relative")
    for s in read.sections:
        used = []
        extents = [(x.offset, x.count * x.stride, x.owner) for x in s.layers]
        extents += [(b.offset, b.size, b.owner) for b in s.blocks]
        for at, span, owner in extents:
            end = at + span
            c.error(at >= s.offset and end <= s.offset + s.size,
                    "LAYER_OUTSIDE_SLICE",
                    "%s: %s runs %d..%d outside a slice of %d..%d"
                    % (s.name, owner, at, end, s.offset, s.offset + s.size),
                    claim="gameplay.section-record-strides")
            used.append((at, end, owner))
        used.sort()
        for (a0, a1, an), (b0, b1, bn) in zip(used, used[1:]):
            c.error(a1 <= b0, "LAYERS_OVERLAP",
                    "%s: %s (%d..%d) overlaps %s (%d..%d)"
                    % (s.name, an, a0, a1, bn, b0, b1),
                    claim="gameplay.section-record-strides")


def outline(t):
    root = OutlineNode(
        "Track game data (stage directory)", kind=outline_mod.CONTAINER,
        offset=0, size=len(t.blob), grade=provenance.OBS,
        claim="gamedata.root",
        fields=[("version", t.version),
                ("stage slots", t.slots),
                ("stages used", t.num_stages),
                ("sections", len(t.sections)),
                ("header bytes", t.header_size),
                ("byte order", "big" if t.big_endian else "little"),
                ("stage record", t.stage_note)])
    root.children.append(OutlineNode(
        "CB4GameDataStruct", kind=outline_mod.LEAF, offset=0,
        size=t.header_size, grade=provenance.OBS, claim="gamedata.root",
        fields=[("declared by", "gen3_mdebug.sqlite, both witnesses"),
                ("sizeof", "%d = 8 + %d*8 + %d*4 + 4 + %d*4"
                 % (t.header_size, t.slots, t.slots, len(t.sections)))]))

    stages = OutlineNode(
        "stages (%d of %d slots)" % (t.num_stages, t.slots),
        kind=outline_mod.CONTAINER, offset=gamedata_mod.ARRAY_BASE,
        size=t.slots * 12, grade=provenance.OBS, claim="gamedata.directory")
    for i in range(t.num_stages):
        ident = t.ids[i] if i < len(t.ids) else ""
        fields = [("id", ident or "(not a GtID)"),
                  ("offset", t.stage_offsets[i])]
        st = t.stages[i] if t.stages and i < len(t.stages) else None
        if st is not None:
            fields += [("track", st.track_id or "(none)"),
                       ("laps", st.laps), ("drivers", st.drivers),
                       ("gold", st.gold)]
            if st.timed:
                fields.append(("time limit", st.time_limit))
            layers = gameplay_mod.read(t, st).layers
            if layers:
                fields.append(("gameplay",
                               ", ".join("%d %s" % (x.count, x.name)
                                         for x in layers)))
            fields += [("%s slice" % x.name,
                        "%d bytes at %d%s"
                        % (x.size, x.offset,
                           " (section start)" if x.on_section else ""))
                       for x in st.sets]
        stages.children.append(OutlineNode(
            ident or "stage %d" % i, kind=outline_mod.LEAF,
            offset=t.stage_offsets[i], size=0, grade=provenance.OBS,
            claim="gamedata.directory", fields=fields))
    root.children.append(stages)

    root.children.append(_gameplay_node(t))
    return root


def _gameplay_node(t):
    """The gameplay world: one node per section, one child per layer.

    A section this project has no reader for is still a row, naming the engine
    routine that reads it — an inventory entry with a next step, rather than a
    gap. Same discipline as `bundle.subsystems()`: an absence states its cause.
    """
    read = gameplay_mod.read(t, _primary(t))
    names = gameplay_mod.section_names(len(t.sections))
    sections = OutlineNode(
        "gameplay world", kind=outline_mod.CONTAINER,
        offset=max(0, t.header_size - len(t.sections) * 4),
        size=len(t.sections) * 4, grade=provenance.OBS,
        claim="gameplay.fixup-is-slice-relative",
        detail="%d layers over %d of %d sections"
               % (len(read.layers), len(read.sections), len(t.sections)))
    for i, s in enumerate(t.sections):
        name = names[i] if i < len(names) else s.name
        got = read.section(name)
        loader = gamedata_mod.SECTION_LOADER.get(name, "")
        fields = [("read by", loader or "no reader recovered yet")]
        if got is not None:
            fields.append(("root", "%s (%d B)"
                           % (got.root, gameplay_mod.SIZEOF[got.root])))
            fields.extend((k, v) for k, v in got.fields.items())
            if got.note:
                fields.append(("note", got.note))
        elif name in read.refusals:
            fields.append(("not read", read.refusals[name]))
        elif name in gameplay_mod.READERS:
            fields.append(("not read", "this stage declares an empty slice"))
        node = OutlineNode(
            name, kind=outline_mod.CONTAINER if got else outline_mod.RAW,
            offset=s.offset, size=max(0, s.end - s.offset),
            grade=provenance.OBS if got else provenance.SUP,
            claim="gameplay.fixup-is-slice-relative", fields=fields)
        for x in (got.layers if got else ()):
            node.children.append(OutlineNode(
                x.name, kind=outline_mod.LEAF, offset=x.offset,
                size=x.count * x.stride, grade=x.grade,
                claim="gameplay.section-record-strides",
                detail="%d x %s" % (x.count, x.record),
                fields=[("declared by", x.owner),
                        ("record", "%s (%d B)" % (x.record, x.stride)),
                        ("count", x.count)]
                       + ([("note", x.note)] if x.note else [])))
        for record, (n, total) in sorted(_block_summary(got).items()):
            node.children.append(OutlineNode(
                "lane geometry: " + record, kind=outline_mod.LEAF,
                offset=None, size=total, grade=provenance.OBS,
                claim="gameplay.section-record-strides",
                detail="%d lane arrays, %d bytes" % (n, total),
                fields=[("record", "%s (%d B)"
                         % (record, gameplay_mod.SIZEOF[record])),
                        ("lane arrays", n), ("bytes", total),
                        ("extent", "bounded by the next array; the record "
                                   "count is not settled")]))
        if name == "CameraData":
            _describe_cameras(t, node)
        sections.children.append(node)
    return sections


def _describe_cameras(t, node):
    """Fill in the `CameraData` section node with the movie it holds.

    **Into that section, not beside it.** An earlier draft appended the movie
    as an extra child of the gameplay world, on the belief that the section
    table does not name it — and a test asserting one child per section
    caught that immediately. The table has named `CameraData` all along;
    `model.gameplay` simply had no reader for it, which is why 30 KB of every
    Generation 3 `.bgd` read as unowned.
    """
    movie = camera_movie(t)
    if movie is None:
        return
    node.detail = "%s, %s" % (counted(len(movie.reels), "reel"),
                              counted(len(movie.key_frames), "key frame"))
    # `OutlineNode` turns `fields` into an OrderedDict at construction, so
    # assigning a list of pairs afterward leaves a node whose fields answer
    # `in` by value rather than by key — which is how the section-shape test
    # caught this. Update the mapping the node already holds.
    node.fields.update([
        ("read by", "CB4CameraMovieManager::Prepare @0x273df0"),
        ("fixed up by", "CB4CameraMovie::FixUp @0x243448"),
        ("record", "CB4CameraMovie (%d B)" % cameramovie_mod.MOVIE_BYTES),
        ("version", movie.version),
        ("capacity", "%d triggers, %d reels, %d key frames"
                     % (movie.max_triggers, movie.max_reels,
                        movie.max_key_frames)),
    ])
    by_type = {}
    for trig in movie.triggers:
        by_type.setdefault(trig.type_name or trig.type_id,
                           []).append(trig)
    for name in sorted(by_type, key=str):
        group = by_type[name]
        frames = sum(len(movie.key_frames_of(movie.reel_of(x)))
                     for x in group if movie.reel_of(x) is not None)
        node.children.append(OutlineNode(
            "camera %s" % name, kind=outline_mod.LEAF,
            offset=movie.offset + cameramovie_mod.TRIGGERS_AT
                   + group[0].index * cameramovie_mod.TRIGGER_BYTES,
            size=len(group) * cameramovie_mod.TRIGGER_BYTES,
            grade=provenance.OBS, claim="cameramovie.trigger-is-not-a-place",
            detail="%s, %s" % (counted(len(group), "reel"),
                               counted(frames, "key frame")),
            fields=[("trigger type", name),
                    ("reels", len(group)),
                    ("key frames", frames),
                    ("note", "a trigger names a reel; it carries no "
                             "position and no radius")]))


def scene(t):
    """The gameplay world as points, one mesh per positional layer.

    Points and no triangles, deliberately: a start line is a sphere and a plane
    normal, a pickup is a position, and inventing a surface for either would
    misrepresent the file. The viewport's point mode renders it, which is why
    no viewer change is needed — the same route `.sgd` and `.bcd` already
    take.

    **Every stage, not only the first**, deduplicated by position: two events
    on one track share a slice, so drawing per stage would draw the same grid
    nineteen times. A layer whose record names no place contributes nothing --
    a traffic valve is a lane and a segment index, not a location.
    """
    out = mesh_mod.Scene(name="gameplay")
    seen = {}
    for stage in (t.stages or [None]):
        for section in gameplay_mod.read(t, stage).sections:
            for x in section.layers:
                if x.record not in gameplay_mod.POSITIONS:
                    continue
                points = seen.setdefault(x.name, [])
                for i in range(x.count):
                    row = gameplay_mod.read_record(
                        t.blob, t.endian, x.offset + i * x.stride, x.record)
                    p = gameplay_mod.position(x.record, row)
                    if p is not None and p not in points:
                        points.append(p)
    for name in sorted(seen):
        if seen[name]:
            out.add_mesh(mesh_mod.Mesh(name=name, vertices=seen[name],
                                       triangles=[], materials=[name]))
    # **The racing line and the traffic network, as geometry.** Each lane is a
    # polyline through the shared node pool, and the node pool itself is a
    # point cloud — the same two things a Generation 1 `.bgd` puts in this
    # view. Drawn per network rather than per lane: a 121-lane Dominator track
    # would otherwise contribute 121 meshes to a view that already has one per
    # trigger kind.
    read = gameplay_mod.read(t, _primary(t))
    for label, section in (("AI lanes", read.section("AILanesData")),
                           ("traffic lanes",
                            read.section("TrafficLanesData"))):
        if section is None:
            continue
        pool = gameplay_mod.nodes(t.blob, t.endian, section)
        if label == "AI lanes" and pool:
            out.add_mesh(mesh_mod.Mesh(name="lane nodes", vertices=list(pool),
                                       triangles=[], materials=["lane nodes"]))
        points = []
        for lane in gameplay_mod.lanes(t.blob, t.endian, section, pool):
            points.extend(lane.points)
        if points:
            out.add_mesh(mesh_mod.Mesh(name=label, vertices=points,
                                       triangles=[], materials=[label]))
    for m in _camera_meshes(t):
        out.add_mesh(m)
    return _logical_scene(out)


def _logical_scene(scene):
    """Tag only BGD inspection geometry; preserve every authored coordinate.

    The original record/layer kind remains available beside the presentation
    role, so this does not relabel triggers, cameras or helpers in the source.
    """
    for index, mesh in enumerate(scene.meshes):
        # Layer labels are not raster names: these points/lines have no
        # authored surface material or texture binding to resolve.
        mesh.materials = []
        scene.place(index, label=mesh.name, mesh_extras={
            "srcsdk.object_role": "logical",
            "srcsdk.logical_kind": mesh.name,
            "srcsdk.mesh_role": mesh.name,
            "srcsdk.logical_scope": "authored BGD inspection points/lines",
        })
    return scene


def _flavour(t):
    """Which `EB4KeyFrameType` spelling this file's build uses.

    Revenge and Dominator **disagree on enumerators 5 and 6** (`Num` and
    `Video` swap), so the names cannot come from one table. The container
    version is the file speaking about itself — Revenge declares 17,
    Dominator 19 — and it is what `model.generations` already keys on. This
    is not a branch on which title the bytes came from.
    """
    return "dominator" if (t.version or 0) >= 19 else "revenge"


def camera_section(t):
    """The offset the file declares for `CameraData`, or None.

    Located by **name in the section table**, never by ordinal: the section
    count varies across the corpus and an index would silently name a
    different section on a build with one fewer.
    """
    names = gameplay_mod.section_names(len(t.sections))
    for i, s in enumerate(t.sections):
        name = names[i] if i < len(names) else s.name
        if name == "CameraData" and s.end > s.offset:
            return s.offset
    return None


def camera_movie(t):
    """The `CB4CameraMovie` this `.bgd` declares, or None.

    None is an ordinary answer: Burnout 3's container carries no movie at any
    offset, and every Generation 1 `.bgd` predates the structure entirely.
    """
    try:
        at = cameramovie_mod.find(t.blob, t.endian, camera_section(t))
        if at is None:
            return None
        return cameramovie_mod.read(t.blob, t.endian, at, _flavour(t))
    except cameramovie_mod.CameraMovieError:
        return None


def _camera_meshes(t):
    """One line-list mesh per trigger type: the replay camera paths.

    **Grouped by trigger type, because that is Generation 2/3's camera
    layer.** Generation 1 stored four `.bcd` files selected by game mode;
    Generation 2/3 stores one movie whose triggers carry an
    `EB4KeyFrameType`, and `CReplayCameraData::Setup`'s jump table has become
    `GetReelFromTriggerType`. Naming the meshes `camera CrashIntro` rather
    than `reel 0..63` is what makes the layer legible in the Objects tab.

    Drawn as **segments, not triangles** — a camera path is a path. A reel
    with one key frame contributes a point and no segment, which is faithful:
    a static pan camera really is one placement.
    """
    movie = camera_movie(t)
    if movie is None:
        return []
    by_type = {}
    for trig in movie.triggers:
        reel = movie.reel_of(trig)
        if reel is None:
            continue
        frames = movie.key_frames_of(reel)
        if not frames:
            continue
        name = "camera %s" % (trig.type_name or trig.type_id)
        verts, segs = by_type.setdefault(name, ([], []))
        base = len(verts)
        verts.extend((f.x, f.y, f.z) for f in frames)
        segs.extend((base + i, base + i + 1) for i in range(len(frames) - 1))
    out = []
    for name in sorted(by_type):
        verts, segs = by_type[name]
        m = mesh_mod.Mesh(name=name, vertices=verts, triangles=[],
                          materials=[name])
        m.segments = segs
        out.append(m)
    return out


def _block_summary(section):
    """`{record: (records, bytes)}` over a section's per-lane arrays.

    Summarized rather than listed: a lane record is itself a root with three
    arrays, so Dominator's `01_V1` has 121 lanes and 363 blocks. The extents
    are all in the span ledger; a tree with 363 sibling rows is not a tree
    anybody reads.
    """
    out = {}
    for b in (section.blocks if section else ()):
        n, total = out.get(b.record, (0, 0))
        out[b.record] = (n + 1, total + b.size)
    return out
