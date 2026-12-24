import hashlib
"""
srcsdk.tools.assetexport — project any Burnout asset into a bundle.

    python -m srcsdk.tools.assetexport <file> <outdir>
    python -m srcsdk.tools.assetexport --kinds

**One entry point, one container, one projection per asset kind.** The SDK had
a complete authoring pipeline for exactly one kind, and every stage of it was
named after that kind: `trackexport`, `track.json`, `.criteriontrack`,
`trackedit`, `trackimport`. Nothing about the *packaging* was track-specific --
only the payload was — so a second kind would have arrived as a parallel copy
of five modules rather than as one function.

This is that function's registry. A kind reaches Blender by registering a
**projection**: something that turns a file into `(document, glb)`. It gets the
container, the manifest contract, the `unavailable` discipline, the Explorer
button and the Blender importer for free, because none of those were ever
about tracks.

    PROJECTIONS["track"]    -> tools.trackexport.build   (473 lines of track)
    PROJECTIONS["vehicle"]  -> _project_vehicle          (this file)

Why the vehicle went second
---------------------------
`tools.authoring` measured it: cars decode on all three platforms — **PS2
359,152, Xbox 361,058 and GameCube 321,810 triangles** — and *"Cars: Export to
Blender"* read `ABSENT`. The single largest gap between what the SDK reads and
what a person can reach, and the one that proves the container is not a rename:
if the abstraction is real, a car costs a projection and no new plumbing.

What a vehicle bundle deliberately does not claim
-------------------------------------------------
Damage morphing, collision, handling and engine sound are all part of what a
car *is*, and none of them is projected. They are named in `unavailable` rather
than omitted, because a bundle that silently has no damage state is
indistinguishable from a car that does not deform — and Burnout's cars are
famously the other thing.

Stdlib-only apart from the SDK.
"""
import argparse
import collections
import json
import os
import re
import struct
import sys

from ..codecs import base as codec_base
from ..core import assetkind
from ..model import bundle as bundle_mod, export as export_mod
from ..model import gltf as gltf_mod, scenesource


class NoProjection(ValueError):
    """This asset kind has no projection yet, and the message says which."""


def _read(path):
    """The asset's bytes. **`core.openable`, never builtin `open`.**

    `path` may be a disc locator (`image!/INTERNAL/PATH`), and this module is
    handed one by every Explorer surface that lists a disc: `discpanel._open`
    passes the locator up by design — no extraction, no temporary file --
    and `openable.read` is the SDK's one answer to *"give me this content"*.

    RC12 B-1: three enabled Blender verbs and three `FileNotFoundError`s,
    all from this function, over a car `openable.read` had already read.
    """
    from ..core import openable
    return openable.read_bytes(path)


# ---------------------------------------------------------------------------
# Identifying what was opened
# ---------------------------------------------------------------------------
def classify(path):
    """Which `core.assetkind` this file is a root of. `""` when none is.

    **Root extensions first, then content.** A `.bgd` is a companion of a
    track and the root of a crash junction; opening one directly is opening a
    junction. A `.dic` is a companion of a car and the root of a texture
    dictionary. Asking `for_format` instead would return every kind that merely
    *touches* the extension, which is a different question and the wrong one
    here.

    An extension is a hint, and a kind whose files carry a weak one cannot be
    expressed by `root` at all — see `_by_content`.
    """
    ext = os.path.splitext(path)[1].lower()
    for kind in assetkind.kinds():
        if ext in kind.root:
            return kind.id
    from ..core import dstracklayout
    if dstracklayout.is_member(path):
        # The files of a DS track are known by their whole names (`l1.lst`):
        # the garage's list has the same extension and is no track.
        return "track"
    return _by_content(path)


#: `{path: kind id}`. A classification reads a window off disk, and the
#: Explorer asks the same question for the same file from several places --
#: the three Blender buttons alone ask three times.
_CONTENT_CACHE = {}


def _by_content(path):
    """The kind whose `root_codecs` claim these **bytes**, or `""`.

    **Extension-only classification made Generation 2/3 tracks second-class.**
    A track that opened, validated, rendered textured and listed 118 rasters
    answered *"not the root of any asset kind the SDK knows"*, because it is
    `STREAMED.DAT` and a kind may only be rooted on an extension. Rooting the
    track kind on `.dat` was never an option: eight families share it.

    So the question is put to the owner that can answer it. A codec's `sniff`
    is the SDK's one authority on *"do these bytes belong to me"*, it is
    measured — `gen2streamed` claims 426 of 426 `STREAMED.DAT` and 0 of 1,233
    other `.dat`, `gen2static` 409 of 409 and 0 of 1,233 — and reusing it
    means `ENVIRO.DAT`, `PROPINST.DAT`, replay, ghost and PSP `PBP` packages
    separate themselves without this module learning anything about them.

    A window, not the whole file: `sniff` is required to decide from one, and
    `gen2streamed`'s docstring records the sprint where reading four whole
    units to identify a file was the bug rather than the fix.
    """
    if path in _CONTENT_CACHE:
        return _CONTENT_CACHE[path]
    kinds = [k for k in assetkind.kinds() if k.root_codecs]
    answer = ""
    if kinds:
        try:
            from ..codecs import base as codec_base
            from ..core import openable
            got = openable.read(path)
            blob = None if got.problem else got.blob
            if blob:
                for kind in kinds:
                    for name in kind.root_codecs:
                        codec = codec_base.get_codec(name)
                        if codec is not None and codec.sniff(blob):
                            answer = kind.id
                            break
                    if answer:
                        break
        except Exception:                                   # noqa: BLE001
            answer = ""
    _CONTENT_CACHE[path] = answer
    return answer


def _foreign_label(path):
    """The codec title when a codec marked `foreign` claims `path`, else `""`.

    Read with the same bytes the open reads (`openable.read`), so the
    Blender refusal and the page name the same thing. The mark is on the
    codecs that read other games' data (`codecs.foreign`, `afs`,
    `xomsound`, `mercurymsc`).
    """
    try:
        from ..core import openable
        got = openable.read(path)
        if got.problem or not got.blob:
            return ""
        codec = codec_base.identify(path, got.blob)
    except Exception:                                       # noqa: BLE001
        return ""
    if codec is None or not getattr(codec, "foreign", False):
        return ""
    return getattr(codec, "title", "") or codec.name


def _content_concept(path):
    """What a codec says this file *is*, when no extension claims it. `""` else.

    **`classify` is extension-keyed and cannot be anything else.** `kind.root`
    is a set of suffixes, so a kind rooted at `.dat` would claim the corpus's
    replays and PSP packages along with its Generation 2 worlds — eight
    families under one name. That is why a Generation 2 track fell through to
    *"not the root of any asset kind the SDK knows"*, which is a false sentence
    about a file the SDK parses into 52 streaming units and 384 meshes.

    **Both halves of that paragraph are now false, and the fix was the one it
    named.** A kind may be rooted by a codec's claim on the *content*
    (`AssetKind.root_codecs`), so `.dat` separates itself without any kind
    claiming the extension; and a Generation 2/3 mesh resolves its material
    through `CB4StreamedTrackPVS`. Generation 2/3 tracks classify as `track`
    and project through `trackexport.build_gen2`.

    This function survives for the case it was really written for: a file the
    SDK identifies and no kind roots. It still routes nothing and still invents
    no kind — it replaces a wrong sentence with a true one.

    **The same bytes the open reads, not a 64 KiB window** (format census
    2026-10-23, finding 5). This read `identify.WINDOW` bytes while
    `tools.openasset.OpenAsset` identifies the file from `openable.read`'s
    default read (64 MiB, so the whole of every file the census found in
    disagreement), and the two answered differently on one page: Revenge PS2
    `STREET/DATA/ICONS.DAT` (110,272 bytes) was *"a Track world (streamed, 1
    player), which the SDK reads"* in the Blender refusal and *"Extension
    carrying at least six formats"*, no codec, everywhere else, because the
    `psw` probe accepts the first 64 KiB and refuses the whole; Revenge Xbox
    `PROPINST.DAT` (94,784 bytes, 365 of them) was *"not the root of any
    asset kind"* beside an open that read it with `gen2props`. Cost, measured
    2026-10-23: the largest of the 368 files the census moved is 11,698,176
    bytes; the read is capped at 64 MiB like the open's (the corpus's largest
    file is 258,445,533 bytes and a streamed whole read of it took 2.6 s,
    so a 64 MiB read is about 0.65 s); `_by_content` already makes this same
    read for every file it is asked about, and the answer is cached per file
    version below, so the three Blender verbs ask once.
    """
    key = _version_key(path)
    if key in _CONCEPT_CACHE:
        return _CONCEPT_CACHE[key]
    answer = ""
    try:
        from ..core import identify as identify_mod
        from ..core import openable
        got_bytes = openable.read(path)
        blob = b"" if got_bytes.problem else got_bytes.blob
        got = identify_mod.identify(path, blob) if blob else None
        if got is not None:
            purpose = identify_mod.purpose_of(got)
            label = got.label.split(" (read by")[0]
            answer = "%s%s" % (label, " — %s" % purpose if purpose else "")
    except Exception:                                          # noqa: BLE001
        answer = ""
    _CONCEPT_CACHE[key] = answer
    return answer


#: `{(path, size, mtime_ns): concept}` — `_content_concept`'s answers.
_CONCEPT_CACHE = {}


def _version_key(path):
    """`(path, size, mtime_ns)` for a file on disk; `(path,)` for an address
    inside a container, whose host's stat is the best witness available."""
    host = str(path).split("!", 1)[0]
    try:
        st = os.stat(host)
        return (str(path), st.st_size, st.st_mtime_ns)
    except OSError:
        return (str(path),)


class ExportVerdict(object):
    """Can this file be projected into a bundle, and if not, why not?

    **The one gate every surface asks.** `core.trackasset` already answers this
    for tracks, and answers it *well* — it distinguishes a `.pss` static half
    from a car from a track missing a companion, each with a sentence written
    for a person. What it necessarily cannot do is say yes to a car, because it
    is the *track's* classifier: it returns `NOT_A_TRACK`, which is true and
    useless when the user opened a car and pressed Export.

    So this delegates rather than re-deciding. A track's verdict is
    `trackasset`'s, unchanged, including its `companion` suggestion. Every
    other kind is decided by whether a projection is registered. Two
    classifiers would be the defect `trackasset`'s own docstring was written
    about.
    """

    __slots__ = ("ok", "kind", "path", "reason", "companion")

    def __init__(self, ok, kind="", path="", reason="", companion=""):
        self.ok = bool(ok)
        self.kind = kind
        self.path = path
        self.reason = reason
        #: A different file to open instead, when there is a better one.
        self.companion = companion

    def __bool__(self):
        return self.ok

    __nonzero__ = __bool__

    def __repr__(self):
        return "<ExportVerdict %s %s>" % ("ok" if self.ok else "no", self.kind)


def verdict(path):
    """Whether `path` can be projected. Returns an `ExportVerdict`."""
    if not path:
        return ExportVerdict(False, reason="Nothing is open.")
    kind = classify(path)
    if kind == "track":
        from ..core import trackasset
        t = trackasset.classify(path)
        return ExportVerdict(bool(t), "track", t.path or path, t.reason,
                             t.companion)
    if not kind:
        foreign = _foreign_label(path)
        if foreign:
            # 2026-10-23: other games on demo discs are listed and
            # identified, and fall outside this project's authoring scope.
            # "The projection is not [complete]" would promise work that is
            # not planned (Revenge NTSC-U `STREET/DATA/ICONS.DAT` is NFL
            # Street 2's, a TERF container).
            return ExportVerdict(
                False, "", path,
                "%s is another game's file carried on this disc (%s). SRC "
                "identifies it and lists what it holds; authoring other "
                "games' data is outside its scope."
                % (os.path.basename(path), foreign))
        named = _content_concept(path)
        if named:
            return ExportVerdict(
                False, "", path,
                "%s is a %s, which the SDK reads but cannot yet project into a "
                "bundle. The reader is complete; the projection is not."
                % (os.path.basename(path), named))
        return ExportVerdict(
            False, "", path,
            "%s is not the root of any asset kind the SDK knows."
            % os.path.basename(path))
    if kind in VIA:
        host, why = VIA[kind]
        return ExportVerdict(
            False, kind, path,
            "A %s travels inside the %s bundle rather than having one of its "
            "own: %s" % (kind, host, why))
    if kind not in PROJECTIONS:
        return ExportVerdict(
            False, kind, path,
            "%s is a %s. Nothing projects that kind yet — %s"
            % (os.path.basename(path), kind,
               unprojected().get(kind, "no projection is registered")))
    # **A registered projection is not a promise about this file.** A kind can
    # be projectable and a particular variant of it still unreadable — a
    # GameCube traffic library reaches a bundle with no models, no geometry and
    # a page of reasons, which is a truthful document and a bad answer to
    # somebody who pressed Export. `enabled implies appliable`: ask the file.
    stopped = _capability_block(path, kind)
    if stopped is not None:
        return ExportVerdict(False, kind, path, stopped)
    return ExportVerdict(True, kind, path,
                         "%s is a %s and can be exported."
                         % (os.path.basename(path), kind))


def kind_codecs(kind_id):
    """The codecs whose claim on a file's content makes it this kind's.

    **Derived, never typed**, the way `blendercap.emitting_extensions` is: a
    kind's `root` extensions joined onto the registry's `Codec.ext`, plus the
    kind's own `root_codecs`. A codec that starts reading one of a kind's
    extensions joins the set by declaring it. Empty for a kind no registered
    codec reads, and an empty set asks nothing of the bytes, so this can
    never make such a kind less exportable than it was.

    Measured over the format census of 2026-10-23 (68,074 files) against the
    four projected kinds: every `.bgv/.btv/.rcx/.rcf/.pc1/.pc2/.pcf/.ac2/
    .ac3/.ac4`, `.dff` and `.tra` file is claimed by a codec in its kind's set
    except the 36 Dolby AC-3 soundtracks named `.AC3`, which no codec claims.
    """
    kind = assetkind.get(kind_id) if hasattr(assetkind, "get") else None
    if kind is None:
        kind = next((k for k in assetkind.kinds() if k.id == kind_id), None)
    if kind is None:
        return frozenset()
    from .. import codecs as codecs_pkg
    names = set(kind.root_codecs)
    for codec in codecs_pkg.registry():
        if any(ext in kind.root for ext in getattr(codec, "ext", ()) or ()):
            names.add(codec.name)
    return frozenset(names)


def _not_this_kind(path, kind, codec, blob):
    """Why a file named like `kind` is not one, in the bytes' own words."""
    name = os.path.basename(path)
    if codec is not None:
        return ("%s is named like a %s file, but its content is read by the "
                "%s codec, which is not a %s reader, so it cannot be "
                "exported as one." % (name, kind, codec.name, kind))
    detected = ""
    try:
        from ..core import identify as identify_mod
        got = identify_mod.identify(path, blob)
        if got is not None:
            detected = got.label.split(" (read by")[0]
    except Exception:                                          # noqa: BLE001
        detected = ""
    if detected:
        return ("%s is named like a %s file, but its content is %s, which no "
                "codec in the SDK reads as a %s, so it cannot be exported as "
                "one." % (name, kind, detected, kind))
    return ("%s is named like a %s file, but no codec in the SDK claims its "
            "content, so it cannot be exported as one." % (name, kind))


def _capability_block(path, kind=""):
    """Why this *file* cannot be exported, or None. Generic, not per format.

    Any codec whose module exposes `capability(obj)` answering in
    `model.assetcapability`'s shape gets this for free — which is the whole
    point of that model being shared. A format without one is unaffected, so
    this can never make an existing kind less exportable than it was.

    **The gate reads bytes and `verdict()` did not, so it must not start
    raising for a path that has none.** Every branch above this one classifies
    by name; adding a content check made `verdict()` throw `FileNotFoundError`
    out of `viewport._sync_track_buttons`, where a widget was merely asking
    whether to enable a button. A file that cannot be opened is not a variant
    this gate has an opinion about — it has read nothing — so it declines to
    block, and the projection raises the specific error when it actually
    reads. Answering "cannot be exported: [Errno 2]" here would replace a
    named refusal with an SDK-level accident, which is the distinction
    `codecs.base.attempt` exists to keep.
    """
    from ..model import assetcapability as cap_mod
    try:
        blob = _read(path)
    except OSError:
        return None
    codec = codec_base.identify(os.path.basename(path), blob)
    # **The kind was decided by the name; the codec that claims the bytes
    # has to agree** (format census 2026-10-23, finding 4). `classify` roots
    # a kind on an extension, and `.ac3` is a Burnout 1 car's extension --
    # so 36 Dolby AC-3 soundtracks named `.AC3` (Burnout 1 PS2,
    # `AUDIO/AC3/`) were offered *Export for Blender (vehicle)* because the
    # branch below returned None for a file no codec claims, and four
    # Legends PSP debug fonts named `.PCF` were offered it because it
    # returned None for a parse the codec refused. Both are files the
    # projection cannot read; the gate now says so in the codec's words.
    readers = kind_codecs(kind)
    if readers and (codec is None or codec.name not in readers):
        return _not_this_kind(path, kind, codec, blob)
    if codec is None:
        return None
    # **`attempt()` rather than `except Exception`.** It is the single place a
    # codec stage's exception may be caught, and the distinction it preserves
    # is the one that matters here: a stage that *raises* is a defect in this
    # SDK and a stage that *refuses* is a fact about the file. Catching both
    # would let a `parse()` bug print as "this variant cannot be exported".
    got = codec_base.attempt(codec, "parse", blob,
                             codec_base.Context(source=path))
    if got.error is not None:
        # A file that will not parse is somebody else's error message, and a
        # more specific one; refusing here would replace it with a vague one.
        # **That holds for a defect, not for a refusal.** A refusal is the
        # codec's own sentence about this file, which is the specific one,
        # and the projection would raise it at the press anyway.
        if got.is_defect:
            return None
        return ("%s cannot be exported: %s"
                % (os.path.basename(path), got.sentence()))
    module = sys.modules.get(type(codec).__module__)
    answer = getattr(module, "capability", None)
    if answer is None:
        return None
    cap = answer(got.value)
    # Xbox indexed24 has a measured geometry projection and a separate bounded
    # return adapter; native container EXPORT remains the PS2 writer contract.
    if type(codec).__module__ == 'srcsdk.codecs.bgv':
        model = codec.model_of(got.value)
        if getattr(model, 'render_encoding', '') == 'x360-opaque':
            from ..codecs import bgvx360render
            if bgvx360render.read_lods(model) is not None:
                return None
        if getattr(model, 'render_encoding', '') in ('xbox-indexed24', 'psp-ge') and cap.ok(cap_mod.PROJECT):
            return None
    if cap.ok(cap_mod.EXPORT):
        return None
    return ("%s cannot be exported: %s"
            % (os.path.basename(path), cap.why or cap.stage(cap_mod.EXPORT).why
               or "this variant does not reach the export stage"))


# ---------------------------------------------------------------------------
# The track
# ---------------------------------------------------------------------------
def _project_track(path, outdir, **opts):
    """Delegated whole to `tools.trackexport`.

    Not moved here. That module is 473 lines of knowledge about how a track's
    five files find each other, which gameplay layer a bundle carries and how
    a lane splits at a discontinuity — all of it about tracks and none of it
    about bundles. Moving it would trade one correct module for a large one.
    """
    from ..core import dstracklayout, trackasset
    from . import trackexport
    # **One kind, two producers, chosen by what the file is.** A Generation
    # 2/3 track has none of the four companions `build()` is written around,
    # so it goes to `build_gen2()` — which reuses the same scene graph, the
    # same texture projection and the same container. The choice is made from
    # content, by the classifier that already made it.
    if os.path.splitext(path)[1].lower() == ".xbw":
        return trackexport.build_b1xbox(path, outdir)
    if dstracklayout.is_world(path):
        return trackexport.build_ds(path, outdir)
    if trackasset.gen2_half(path):
        return trackexport.build_gen2(path, outdir)
    return trackexport.build(path, outdir,
                             layer=opts.get("layer",
                                            trackexport.DEFAULT_LAYER))


# ---------------------------------------------------------------------------
# The vehicle
# ---------------------------------------------------------------------------
#: A car's render objects fall into groups the codec already names. `wheel` is
#: not in `RenderObject.kind` — wheels are placements of main objects through
#: `wheel_matrices` — so the group is read from the placement, not the object.
_GROUPS = ("main", "flying")


def _matrix_row(m):
    """A 3x4 matrix as twelve floats, rounded the way the bundle rounds.

    Four decimals, the same quantum `tools.trackexport` uses for a position
    and `model.trackedit._bundle_quantum` measures its tolerance from. Using a
    different precision here would mean a future vehicle return path could not
    reuse the diff.
    """
    return [round(float(v), 4) for v in m] if m else None


def _rig_document(model, hull):
    """A Generation 2/3 vehicle's deformation graph, or None.

    **One document, because it is one graph.** The bones, the body parts, the
    wheels, the tag points and the collision hull's per-vertex skinning all
    share explicit domains. B3 has eight body handles plus six part-local
    two-link pairs; later PS2 has nineteen stored main slots plus three bones
    per part. `blender.scenebuild` preserves these separate coordinate spaces.

    Full precision, deliberately, unlike `_matrix_row`. That function rounds to
    the bundle's four-place quantum so `model.trackedit`'s tolerance still
    applies to a *writable* placement; nothing here is writable, so rounding
    would lose bits for no benefit and would make a rest pose that does not
    quite invert its own skin-to-bone matrix.
    """
    # Named deformation consumers are independently proven for PS2 only.
    # Native records remain inspectable, but raw float-looking weights, tag
    # enums and local matrix frames must not become an invented Blender rig.
    if model is not None and getattr(model, 'render_encoding', '') != 'ps2-dma':
        return None
    from ..codecs import bgvmodel

    rig = bgvmodel.rig_of(model) if model is not None else None
    tags = bgvmodel.tag_points(model) if model is not None else []
    if rig is None and not tags:
        return None
    # Tag points may still be useful when a rig cannot be solved. Writing nothing here
    # would lose 11,971 decoded lights, exhausts and axle centers.
    if rig is None:
        rig = bgvmodel.VehicleRig()
        rig.refused = ""
        rig.rig_type = None
    doc = {
        "rig_type": rig.rig_type,
        "rig_type_name": rig.rig_type_name if rig.rig_type is not None else "",
        "bone_count": len(rig.body_bones()) if not rig.refused else 0,
        "stored_bone_slots": len(rig.bones),
        "refused": rig.refused,
        "graph_agrees_with_rig_type": rig.graph_agrees,
        "bone_length_unit": "",
        "bones": [],
        "body_parts": [],
        "wheels": [],
        "tags": [],
        "payload_sets": [],
        "collision_skin": [],
    }
    if rig.refused:
        # A rig that does not solve still produces a document, because the
        # bundle has to be able to say *why* there is no armature. An empty
        # `bones` with a `refused` sentence is a different fact from a file
        # whose layout states no rig at all, which produces no document.
        return doc
    for bone in rig.body_bones():
        if not bone.used:
            # **A slot this rig does not use is not a bone.** `GetNumBones`
            # says rig 1 has 17 of its 19 slots; building the other two would
            # put empties in the armature that no table names.
            continue
        doc["bones"].append({
            "index": bone.index,
            # Criterion's own, out of `EMainBodyBoneName` through the rig's
            # own `GetBoneEnum` table — the difference between `bone05` and
            # `eBoneFrontR_Roof` in an outliner.
            "name": bone.name,
            "parent": bone.parent,
            "matrix": [float(v) for v in bone.object],
            "local_matrix": [float(v) for v in bone.local],
            # Carried and unnamed: see `bgvmodel.BONE_LENGTH_READINGS_REFUTED`.
            "length": float(bone.length),
        })
    for part in rig.parts:
        doc["body_parts"].append({
            "index": part.slot,
            "part_type": part.type_name,
            "sub_bone_space": "part-local",
            "sub_bone_mechanism": part.mechanism,
            "stored_bone_indices": list(part.stored_bone_indices),
            "bones": [int(b) for b in part.bones],
            "weights": [float(w) for w in part.weights],
            "hinge": {"axis": bgvmodel.HINGE_AXES.get(part.hinge_axis,
                                                      part.hinge_axis),
                      "max_angle": float(part.hinge_max_angle),
                      "unit": bgvmodel.HINGE_ANGLE_UNIT},
            "attach_points": [
                {"position": [float(v) for v in pos],
                 "bones": [int(b) for b in bones],
                 "weights": [float(w) for w in weights]}
                for pos, bones, weights in part.attach_points],
            "sub_bones": [
                {"index": j, "parent": part.sub_parents[j],
                 "matrix": ([float(v) for v in part.sub_bones[j]]
                            if part.sub_bones[j] else None),
                 "local_matrix": ([float(v) for v in part.sub_locals[j]]
                                  if part.sub_locals[j] else None),
                 "length": float(part.sub_lengths[j])}
                for j in range(len(part.sub_bones))],
        })
    for slot in sorted(rig.wheels):
        bones, weights = rig.wheels[slot]
        doc["wheels"].append({"index": slot,
                              "bones": [int(b) for b in bones],
                              "weights": [float(w) for w in weights]})
    for tag in tags:
        doc["tags"].append({
            "kind": tag.kind, "kind_name": tag.kind_name, "index": tag.index,
            "position": [float(v) for v in tag.position],
            "size": float(tag.size),
            # Carried unnormalised on purpose: 515 of 12,152 are not unit.
            "normal": [float(v) for v in tag.normal],
            "cone": float(tag.cone),
            # **`colour`, and the add-on decides.** `blender.scenebuild` reads
            # `tag.get("colour")` and cannot import a constant to agree with —
            # `tools.blender_launch` copies the add-on out of the tree — so the
            # reader's spelling is the contract. `bgvmodel.VehicleTag` names the
            # field the same, and so do the two legs that carry it home,
            # `carauthoring.ANCHOR_STAMPS`' `srcsdk.colour` and
            # `vehicletagauthor`'s `row.get("colour")`. `test_rigcontract` reads
            # every side from source.
            "colour": [int(v) for v in tag.colour],
            "bones": [int(b) for b in tag.bones],
            "weights": [float(w) for w in tag.weights],
        })
    for record in bgvmodel.payload_sets(model):
        doc["payload_sets"].append({
            "index": record.index, "flags": record.flags,
            "payloads": [
                {"index": item.index, "part_id": item.part_id,
                 "part_name": item.part_name, "flags": item.flags,
                 "part_index": item.part_index,
                 "matrix": ([float(v) for v in item.transform]
                            if item.transform else None)}
                for item in record.payloads],
        })
    # **Each body-part vertex's own share of its part's two bones** (RC22).
    # The car's file states it per vertex, in the influence lanes, and the
    # import used to drop it, so a clone of a retail car got the authored
    # default instead of bending like itself. One row per drawn body-part
    # block of every level, stated per vertex and per face corner; the
    # add-on writes it into the part's `Burnout Part Bone A` group.
    from ..model import vehiclepartweights
    finest = bgvmodel.detail_lod(model) if model is not None else None
    doc["part_vertex_influences"] = (
        vehiclepartweights.retail_influences(model)
        if finest is not None else [])
    doc["part_weight_group"] = vehiclepartweights.GROUP
    doc["part_vertex_shares"] = (
        vehiclepartweights.retail_shares(model)
        if finest is not None else [])
    # **And the body's own lanes, as zone weights (RC24, audit F7).** One
    # row per drawn body block of every level, per vertex and per face
    # corner, `[[zone, weight], ...]` with the weight byte over 252; the
    # add-on writes them into the eight `Burnout Body` groups, so a clone
    # shows and keeps its car's own crumple instead of the zone rule.
    from ..model import vehiclebodyweights
    doc["body_weight_groups"] = list(vehiclebodyweights.GROUPS)
    doc["body_vertex_weights"] = (
        vehiclebodyweights.retail_rows(model)
        if finest is not None else [])
    if hull is not None:
        # **The join, stated once.** A hull vertex names two of the same bones
        # and the share it takes from each, which is what lets Blender skin the
        # collision shell to the armature the body already uses instead of
        # standing a second, unrelated shape beside it.
        for i, (b0, b1) in enumerate(hull.bones):
            w0, w1 = hull.weights[i]
            doc["collision_skin"].append({"vertex": i, "bones": [b0, b1],
                                          "weights": [float(w0), float(w1)]})
    return doc


#: Generation 0's PS2 car extensions. The projection dispatches on these
#: rather than on a title, because the two generations store a car
#: differently enough that one function cannot read both — and the *bundle*
#: they produce is identical, which is the part that matters.
_GEN0_VEHICLE = (".pc1", ".pc2", ".pcf", ".ac2", ".ac3", ".ac4")

#: Generation 2/3's vehicle container. One parser serves both extensions --
#: 187 of 187 paired files share a version word — so this is one branch.
_GEN23_VEHICLE = (".bgv", ".btv")


#: What happens to a painted Burnout 2 car skin (RC23): the sentence the
#: export and the Explorer show where the writer takes it.
RCX_SKIN_WRITTEN = ("Paint this skin in Blender and save: SRC writes it back "
                    "into the car (both its race and front-end models), "
                    "keeping every colour you did not touch, and reports any "
                    "colour it had to fit into the car's 256-colour palette")

#: Why a Burnout 2 car's skin is a picture in the bundle (RC21 Candidate 2).
#: The one sentence the export, the add-on's refusal and the Explorer show.
RCX_SKIN_REASON = ("SRC writes a Burnout 2 PlayStation 2 car's skin "
                   "(layout 0x000B) and this image is not that skin -- the "
                   "rev counter dial, or a car of another platform or layout "
                   "-- so it is a picture: painting it changes nothing in the "
                   "game, and the add-on refuses to save a painted copy")


def _project_vehicle(path, outdir, **opts):
    """Project one car into a bundle. Returns the document.

    Two readers, one bundle. `.rcx`/`.rcf` is Generation 1's
    `RaceCarStreamStructure` with its skin embedded; `.pc*`/`.ac*` is
    Generation 0's `RaceCarHeader` over a RenderWare image whose textures live
    in a sibling `.dic`. Everything after the read — the glTF, the texture
    index, the manifest, the `unavailable` contract — is shared.
    """
    ext = os.path.splitext(path)[1].lower()
    if ext in _GEN0_VEHICLE:
        return _project_gen0_vehicle(path, outdir, **opts)
    if ext in _GEN23_VEHICLE:
        return _project_gen23_vehicle(path, outdir, **opts)
    from ..codecs import rcx as rcx_mod
    from ..core import preview

    stem = os.path.splitext(os.path.basename(path))[0]
    verdict = scenesource.scene_of(path)
    if verdict.outcome == scenesource.UNREADABLE:
        raise ValueError("%s: %s" % (os.path.basename(path), verdict.reason))

    codec = rcx_mod.RcxCodec()
    car = codec.parse(_read(path), codec_base.Context(source=path))
    scene = verdict.scene if verdict.has_scene else codec.scene(car)

    # **The skin travels with the geometry.** A car embeds and names its own
    # raster, and the name is identical across all three platforms — which is
    # why texture *identity* migrates even though the representation does not.
    images = {}
    for track in (codec.previews(car).get(preview.IMAGE) or []):
        if getattr(track, "rgba", None):
            images[track.label] = track

    glb = b""
    if scene is not None and scene.meshes:
        glb = gltf_mod.glb_bytes(scene, textures=images, source_name=stem,
                                 blended=scene.material_alpha)

    # **A car's skin is a file in the package, exactly as a track's is.** The
    # GLB carries an RGBA copy for display; glTF has no index space, so a skin
    # that traveled only that way could never be written back. Same producer,
    # same projection, same manifest index — adding the kind was
    # `vehicle_sites` and nothing else, which is what "adding a kind is a
    # registration" is supposed to mean.
    from ..model import textureedit
    sites = textureedit.vehicle_sites(car)
    editable = textureedit.images_from_sites(car.blob, sites,
                                             os.path.basename(path))
    # A PS2 car's other picture is its rev counter dial: the encoder exists
    # and the platform's sentence would be false about it.
    texture_payloads, texture_index = textureedit.project(
        editable, view_only=list(images.values()),
        reason=RCX_SKIN_REASON if editable else
               "this platform's car paint decodes and the SDK has no encoder "
               "for it yet, so this PNG is a picture of the skin rather than "
               "the skin")
    # **Offered only where something writes it** (RC21 Candidate 2, audit
    # D4; RC23). Since RC23 the car route writes the skin
    # (`model.vehicleskinb2` through `tools.rcxreturn`): a PS2 car of layout
    # 0x000B whose skin raster has the one writable shape keeps its skin
    # editable. Everything else -- the rev counter, which the product does
    # not offer, and a car the writer does not take -- is marked for what it
    # is, and the add-on refuses a painted read-only image at save
    # (`blender.sceneread`).
    from ..model import vehicleskinb2
    writable_skin = None
    if (car.version & 0xFFFF) == 0x000B and car.endian == "<":
        try:
            writable_skin = vehicleskinb2.skin_site(car.blob, path).name
        except vehicleskinb2.SkinRefused:
            writable_skin = None
    for entry in texture_index:
        if not entry.get("editable"):
            continue
        if writable_skin and (entry.get("name") or "").lower() ==                 writable_skin.lower():
            entry["reason"] = RCX_SKIN_WRITTEN
            continue
        entry["editable"] = False
        entry["reason"] = RCX_SKIN_REASON

    unavailable = {}
    if not images:
        # **Say why *this* platform failed.** A single sentence naming
        # GameCube's cause was shown to Xbox users too, which is a wrong
        # explanation rather than a missing one — and a wrong explanation is
        # worse, because it sends somebody to look in the wrong place.
        #
        # The skin's *identity* still travels in `logical.skin`: every platform
        # names the same raster (`classic`, `cscoupe`, `stockcar`), and only
        # the representation differs — PS2 512x256 @8bpp palettised, Xbox
        # 512x512 @32bpp DXT, GameCube 512x256 @4bpp.
        why = {
            "gc": "The GameCube native car-paint payload and encoding are "
                  "not decoded yet.",
            "xbox": "The Xbox native raster extension or compressed pixel "
                    "span could not be decoded.",
        }.get(car.platform or "",
              "The car's paint image could not be read on this platform.")
        if car.texture_name or car.texture_label:
            why += (" Its name (%s) is still recorded."
                    % (car.texture_name or car.texture_label))
        unavailable["skin"] = bundle_mod.unavailable_entry(
            why, bundle_mod.UNSUPPORTED)
    if scene is None or not scene.meshes:
        unavailable["geometry"] = bundle_mod.unavailable_entry(
            verdict.reason, bundle_mod.UNSUPPORTED)
    # **Named, never omitted, and each one says which of the four it is.** See
    # the module docstring for why they are named at all; the states matter
    # because "we chose not to" and "we cannot" were previously the same row.
    if (car.platform or "").lower() == "ps2":
        unavailable["shading normals"] = bundle_mod.unavailable_entry(
            "This car's stored normals do not match its surface, so they "
            "were left out on purpose. Blender computes better ones. "
            "Nothing you can edit is affected.",
            bundle_mod.OMITTED)
    unavailable["damage"] = bundle_mod.unavailable_entry(
        "Crash deformation is not exported yet.", bundle_mod.UNSUPPORTED)
    unavailable["collision"] = bundle_mod.unavailable_entry(
        "The SDK decodes the vehicle collision cage; this Blender "
        "bundle does not export it yet.",
        bundle_mod.UNSUPPORTED)
    unavailable["handling"] = bundle_mod.unavailable_entry(
        "Handling values are stored away from the car file and cannot be "
        "matched to it yet.", bundle_mod.UNSUPPORTED)
    unavailable["sound"] = bundle_mod.unavailable_entry(
        "Engine sound is a separate asset. Export it on its own.",
        bundle_mod.OMITTED)

    parts = []
    for obj in car.objects:
        if obj.kind not in _GROUPS:
            continue
        parts.append({
            "index": obj.index,
            "group": obj.kind,
            "pipeline": obj.pipeline_name or "",
            "vertices": obj.vertex_count(),
            "material_colour": (list(obj.material_colour)
                                 if obj.material_colour else None),
            "decoded": not obj.undecoded_reason,
            "undecoded_reason": obj.undecoded_reason or "",
        })

    # **The array is six wide and the car declares how many it uses.** The
    # codec's own comment says `RwMatrixTag[6]`, and `placements_for` slices to
    # `num_wheels`; projecting all six reported a six-wheeled car. A fixed
    # array is not a count, which is the same distinction `model.registry`
    # makes between `count` and `capacity`.
    wheels = [{"index": i, "matrix": _matrix_row(m)}
              for i, m in enumerate((car.wheel_matrices or ())[:car.num_wheels])
              if m is not None]
    flying = [{"index": i, "matrix": _matrix_row(m)}
              for i, m in enumerate((car.flying_matrices or ())[:car.num_flying])
              if m is not None]

    lo, hi = car.bbox if car.bbox else ((0, 0, 0), (0, 0, 0))
    doc = {
        "kind": "vehicle",
        "name": stem.upper(),
        "source": os.path.basename(path),
        "projected_from": car.platform or "ps2",
        # **The declared revision, not the platform.** `.rcx` states its own
        # layout revision and branching on `ctx.platform` instead is the defect
        # `BOTTLENECK_ANALYSIS.md` records.
        "revision": {"family": car.revision_family,
                     "format_version": car.format_version},
        "materials": export_mod.material_names(scene) if scene else [],
        "counts": {
            "meshes": len(scene.meshes) if scene else 0,
            "triangles": scene.triangle_count() if scene else 0,
            "placements": len(scene.placements()) if scene else 0,
            "materials": len(export_mod.material_names(scene)) if scene else 0,
            "textures": len(texture_index) or len(images),
            "textures_editable": sum(1 for e in texture_index
                                     if e["editable"]),
            "main": car.num_main,
            "wheels": car.num_wheels,
            "flying": car.num_flying,
            "shadow_wheels": car.num_shadow_wheels,
            "wheel_matrix_slots": len(car.wheel_matrices or ()),
            "parts": len(parts),
        },
        "logical": {
            "source_file": os.path.basename(path),
            "bounds": {"min": [round(float(v), 4) for v in lo],
                       "max": [round(float(v), 4) for v in hi],
                       "radius": round(float(car.object_radius or 0.0), 4)},
            "glass_opacity": (round(float(car.glass_opacity), 4)
                              if car.glass_opacity is not None else None),
            "parts": parts,
            "wheels": wheels,
            "flying": flying,
            "skin": ({"name": car.texture_name or car.texture_label or "",
                      "width": car.texture_width,
                      "height": car.texture_height,
                      "depth": car.texture_depth} if car.texture_name
                     or car.texture_label else None),
            # **The car's tag points** (RC23): lamps, indicators, exhaust,
            # glass shards, steam, fire, siren, in slot order, engine space.
            # The add-on draws each as an arrow in *Burnout 2 Tags*; moving,
            # turning, deleting or duplicating one is written back
            # (`model.rcxtags` through `tools.rcxreturn`).
            "tags_b2": [{"class": cls.name, "slot": slot,
                         "position": [float(v) for v in car.tags[slot].position],
                         "direction": [float(v) for v in
                                       car.tags[slot].direction]}
                        for cls in (car.tag_classes or ())
                        for slot in cls.slots()]
            if (car.platform or "ps2").lower() == "ps2" else [],
        },
        bundle_mod.TEXTURE_INDEX: texture_index,
        "unavailable": unavailable,
    }
    return bundle_mod.write(outdir, doc, glb if glb else None,
                            payloads=texture_payloads, source_file=path)


def _project_model(path, outdir, **opts):
    """Project one `.dff` RenderWare clump into a bundle. Returns the document.

    **Generation 0 splits what Generation 1 combines, and that is the whole
    difference this function encodes.** A Burnout 2 car embeds its own skin, so
    `_project_vehicle` reads geometry and pixels out of one file. A Burnout 1
    model stores *names* and no pixels: `BUS.DFF` asks for `pbus`, `glass` and
    `undersde`, and the rasters are in two different `.dic` in two different
    directories. So the only new thing here is the join, and it is delegated to
    `knowledge.resolve` — a codec may not go looking for a sibling, and this
    tool is the layer that may.

    Everything else is the container doing what it already does. No second
    manifest key, no second exporter, no branch on which title the bytes came
    from.
    """
    from ..knowledge import resolve
    from ..model import textureedit

    stem = os.path.splitext(os.path.basename(path))[0]
    verdict = scenesource.scene_of(path)
    if verdict.outcome == scenesource.UNREADABLE:
        raise ValueError("%s: %s" % (os.path.basename(path), verdict.reason))
    scene = verdict.scene

    names = export_mod.material_names(scene) if scene else []
    images = resolve.dictionary_images(path, names)

    glb = b""
    if scene is not None and scene.meshes:
        glb = gltf_mod.glb_bytes(scene, textures=images, source_name=stem,
                                 blended=scene.material_alpha)

    # **View-only, and the reason is the honest one.** These rasters decode and
    # `model.pixels` can even re-encode the PS2 ones — but they live in a
    # *different file* from the asset being exported, so writing one back is an
    # edit to a texture dictionary, not to this model. Marking them editable
    # here would promise a return path this bundle does not have.
    texture_payloads, texture_index = textureedit.project(
        {}, view_only=list(images.values()),
        reason="this model names its textures and stores none; the pixels "
               "belong to a texture dictionary, so editing them here would "
               "not be an edit to this model")

    unavailable = {}
    if scene is None or not scene.meshes:
        unavailable["geometry"] = bundle_mod.unavailable_entry(
            verdict.reason, bundle_mod.UNSUPPORTED)
    unresolved = [n for n in names if n not in images]
    if unresolved:
        # **Distinguish "has no texture" from "we could not find it."** A
        # material with no TEXTURE chunk is named `materialN` by
        # `rwgeometry._material_names`, and a low-detail model legitimately has
        # nothing but those. Reporting them as missing rasters would invent a
        # defect out of a modeling decision.
        untextured = [n for n in unresolved if _UNTEXTURED.match(n)]
        missing = [n for n in unresolved if n not in untextured]
        if missing:
            unavailable["textures"] = bundle_mod.unavailable_entry(
                "No texture dictionary in this build holds %s. The model "
                "still names them, and the geometry is unaffected."
                % ", ".join(sorted(missing)[:6]), bundle_mod.UNSUPPORTED)
        if untextured:
            unavailable["untextured surfaces"] = bundle_mod.unavailable_entry(
                "%d of this model's materials carry no texture at all — they "
                "are flat colour. That is how the model was authored, not "
                "something the SDK failed to read." % len(untextured),
                bundle_mod.OMITTED)
    unavailable["collision"] = bundle_mod.unavailable_entry(
        "A standalone model carries no collision. Track collision does read.",
        bundle_mod.UNSUPPORTED)

    lo, hi = scene.bounds() if scene else ((0, 0, 0), (0, 0, 0))
    doc = {
        "kind": "model",
        "name": stem.upper(),
        "source": os.path.basename(path),
        # **Read from the file, never from the folder.** The library id is in
        # every chunk header and says which RenderWare built it — the same
        # rule `.rcx` follows when it branches on its declared revision rather
        # than on `ctx.platform`.
        "projected_from": "renderware",
        "revision": {"library_id": _library_id(path)},
        "materials": names,
        "counts": {
            "meshes": len(scene.meshes) if scene else 0,
            "triangles": scene.triangle_count() if scene else 0,
            "vertices": scene.vertex_count() if scene else 0,
            "placements": len(scene.placements()) if scene else 0,
            "materials": len(names),
            "textures": len(texture_index),
            "textures_resolved": len(images),
        },
        "logical": {
            "source_file": os.path.basename(path),
            "bounds": {"min": [round(float(v), 4) for v in lo],
                       "max": [round(float(v), 4) for v in hi]},
            "textures": [{"material": n, "resolved": n in images}
                         for n in names],
        },
        bundle_mod.TEXTURE_INDEX: texture_index,
        "unavailable": unavailable,
    }
    return bundle_mod.write(outdir, doc, glb if glb else None,
                            payloads=texture_payloads, source_file=path)


#: `rwgeometry` names a material with no TEXTURE chunk `materialN`. Matching it
#: here rather than re-deriving the rule keeps one owner for the convention.
_UNTEXTURED = re.compile(r"^material\d+$")


def _library_id(path):
    """The RenderWare version the file declares, as `bin.rwchunk` renders it.

    Every chunk header carries it, so this reads twelve bytes rather than
    re-parsing. `""` when the header is not there to read — a bundle should
    not fail to write because a provenance field could not be filled in.
    """
    from ..bin import rwchunk
    from ..core import openable
    try:
        head = openable.read_bytes(path, rwchunk.HEADER_SIZE)
        if len(head) < rwchunk.HEADER_SIZE:
            return ""
        _t, _s, version = struct.unpack("<III", head)
        return rwchunk.version_string(version)
    except (OSError, struct.error):
        return ""


def _damage_inputs(model, rig_doc, n_hinges):
    """What of the damage model this particular car actually authors.

    Composed from the counts rather than asserted, because the same sentence
    has to be true of a Generation 3 car — nineteen bones, six hinged parts --
    and of a Generation 2 one, whose rig region is unread. The first version
    read *"the 0-bone rig, 6 detachable parts, 0 hinge pairs"* on Generation 2,
    which lists two things it does not have in order to reach a third.
    """
    parts = []
    bones = len(rig_doc["bones"]) if rig_doc else 0
    if bones:
        parts.append("a %d-bone rig with the skin weights that decide which "
                     "vertices each bone moves" % bones)
    n_parts = model.num_body_parts if model is not None else 0
    if n_parts:
        parts.append("%d detachable part%s"
                     % (n_parts, "" if n_parts == 1 else "s"))
    if n_hinges:
        parts.append("%d hinge axis and limit pair%s"
                     % (n_hinges, "" if n_hinges == 1 else "s"))
    if not parts:
        return ("none of it — this file declares no rig, no detachable part "
                "and no hinge, so there is nothing for damage to move")
    tail = (" Open `Body parts` to see what deforms and how far."
            if n_parts else "")
    return "%s.%s" % (", ".join(parts[:-1]) + (" and " if len(parts) > 1
                                               else "") + parts[-1], tail)


def _shared_sentence(resources):
    """Why a named resource is not in this bundle, in the grader's own words.

    One sentence for however many resources share an owner, because a modder
    reading *"UnbrokenGlass is in Data/Global.txd"* twice learns nothing the
    second time. The owner and the mechanism come from
    `model.renderresource`; nothing here restates where a texture lives.
    """
    by_owner = {}
    for res in resources:
        by_owner.setdefault(res.source or "another file", []).append(res.name)
    parts = []
    for owner, names in sorted(by_owner.items()):
        parts.append("%s %s named in %s and owned by the build, not by this "
                     "car — copying %s in would claim an ownership the "
                     "engine does not give this file"
                     % (", ".join(sorted(names)),
                        "is" if len(names) == 1 else "are",
                        owner, "it" if len(names) == 1 else "them"))
    return "; ".join(parts)


def _project_x360_vehicle(path, outdir, container, model):
    """Read-only native source objects; generic PS2 metadata is not projected."""
    from ..codecs import bgvx360render, bgvx360write
    native_ok, native_why = bgvx360write.writable(container)
    lods = bgvx360render.read_lods(model)
    if lods is None:
        raise ValueError('Xenon source-stream geometry failed validation')
    finest = next(l.level for l in lods if l is not None)
    scene = bgvx360render.source_scene(model, [finest], source_sha256=hashlib.sha256(container.source).hexdigest())
    visible = [i for i,geo in enumerate(scene.meshes) if geo.triangles]
    carried_empty = [json.loads(scene.mesh_extras_for(i)['srcsdk.x360_mesh'])
                     for i,geo in enumerate(scene.meshes) if not geo.triangles]
    stem = os.path.splitext(os.path.basename(path))[0]
    doc = {
        'kind': 'vehicle', 'name': stem.upper(), 'source': os.path.basename(path),
        'projected_from': 'x360', 'geometry_return': 'x360-fixed-position-uv0-1' if native_ok else None,
        'x360_meshes': [json.loads(scene.mesh_extras_for(i)['srcsdk.x360_mesh']) for i in visible],
        'carried_empty_native_draws': carried_empty,
        'revision': {'generation': 'gen23', 'version': '0x%02X' % container.version,
                     'render_encoding': bgvx360render.ENCODING},
        'geometry_purpose': 'Independent native source-object local streams; assembled placements are unread.',
        'counts': {'meshes': len(visible), 'placements': len(visible),
                   'vertices': sum(len(scene.meshes[i].vertices) for i in visible), 'triangles': scene.triangle_count(),
                   'lods': sum(l is not None for l in lods), 'textures': 0},
        'logical': {'body_parts': [], 'wheels': []},
        'materials': [],
        'unavailable': {
            'position-return': "Edit Mode vertex positions and UV0 return in place, each vertex inside its object's original vertex box and origin distance; topology, packed normals, rig and all other native payload bytes are carried.",
            'placements': 'Source local coordinate arrays are decoded; assembled part and wheel placement fields are unread.',
            'tangents': 'Native packed normals are decoded; tangents, UV1 and shader-specific tangent handedness remain unread.',
            'deformation': 'Native blend palettes and shader deformation are unread.',
            'textures': bundle_mod.unavailable_entry(
                'Native texture resources and their consumer bindings are unread.',
                bundle_mod.UNSUPPORTED, word='UNREAD'),
            'rig': 'Xbox360 header offsets differ from PS2; PS2 rig fields are not projected.',
            'collision': 'Native collision, physics and runtime identity are not projected.'}}
    # The native appearance records travel with their unknown owner, as on Xbox and PSP: the
    # geometry branch added for X360 had dropped the index, so a bundle said nothing about them.
    from ..codecs import bgv as bgv_mod
    from ..model import renderresource
    doc[bundle_mod.SHARED_RESOURCES] = [
        {'name': res.name, 'owner': res.source, 'ownership': res.ownership, 'reason': res.evidence}
        for res in bgv_mod.render_resources(container)
        if res.ownership in (renderresource.UNREAD, renderresource.UNKNOWN)]
    if not native_ok:
        doc['unavailable']['vehicle-geometry-writeback'] = native_why
    return bundle_mod.write(outdir, doc, gltf_mod.glb_bytes(scene, source_name=stem), source_file=path)


#: The first half of every Generation 2/3 paint note: why a PNG in the bundle
#: is a picture and not the skin, which is the same on every platform.
_GEN23_PAINT_VIEW_ONLY = (
    "a Generation 2/3 vehicle's paint is carried verbatim by the writer and "
    "this bundle's return route carries records, not rasters, so a PNG "
    "painted here has no way back in")


def _gen23_paint_note(model):
    """The note a bundled Generation 2/3 paint PNG carries, per platform.

    **Corrected 2026-10-24.** Every car got one sentence ending *"the skin
    itself is writable through model.vehicleskin, which `python -m
    srcsdk.tools.textures import` drives"* — true of a PS2 car the PS2 writer
    accepts and of nothing else. Since P5a an Xbox car ships its decoded paint
    too, and the sentence sent its reader to a writer that refuses it. Each
    writer is asked rather than the platform being assumed. Xbox 360 ships no
    paint PNG (its bundle states the textures as unread instead), so it gets
    no note here. Tested per platform in `tests.test_gen23vehicleexport`.
    """
    from ..model import vehicleskin
    if model is None:
        return _GEN23_PAINT_VIEW_ONLY
    encoding = getattr(model, "render_encoding", "unknown")
    tail =("python -m srcsdk.tools.textures import` drives")
    if encoding == "psp-ge":
        from ..model import pspvehicleskin
        skin = pspvehicleskin.skin_or_none(model)
        if skin is not None and skin.writable:
            return (_GEN23_PAINT_VIEW_ONLY + "; on this PSP car the skin "
                    "itself is writable through model.pspvehicleskin, which "
                    "`" + tail)
        return (_GEN23_PAINT_VIEW_ONLY + "; this PSP car's skin is decoded "
                "and not writable: %s"
                % (skin.why if skin is not None else
                   "model.pspvehicleskin reads no skin here"))
    if encoding == "xbox-indexed24":
        return (_GEN23_PAINT_VIEW_ONLY + "; this Xbox car's paint is a "
                "palettized D3DFMT_P8 texture that SRC decodes for viewing "
                "and export, and no Xbox paint writer exists, so it cannot "
                "be written by any route")
    if vehicleskin.skin_or_none(model) is not None:
        return (_GEN23_PAINT_VIEW_ONLY + "; the skin itself is writable "
                "through model.vehicleskin, which `" + tail)
    return (_GEN23_PAINT_VIEW_ONLY + "; this car's skin is not writable: %s"
            % vehicleskin.refusal_of(model))


def _project_gen23_vehicle(path, outdir, **opts):
    """Generation 2/3's car: `CB4VehicleData` out of a `.bgv` or a `.btv`.

    **Registration, not a new kind.** A Burnout 3 car is the same concept as a
    Burnout 2 one and reaches the same bundle; what differs is the
    serialization, which is why this is a branch in the vehicle projector
    beside Generation 0's and not a fifth entry in `PROJECTIONS`.

    **Every verdict here is asked, never restated.** `bgv.capability()` already
    owns whether this file yields geometry and why not, so the `unavailable`
    entry quotes it rather than composing a second sentence that could drift
    from it — the defect `core.verbs` and the ladder have both had to correct.
    """
    from ..codecs import bgv as bgv_mod, bgvmodel, bgvwrite
    from ..core import preview as preview_mod
    from ..model import assetcapability as cap_mod, renderresource, textureedit
    from ..model import vehicleedit

    stem = os.path.splitext(os.path.basename(path))[0]
    codec = bgv_mod.VehicleContainerCodec()
    obj = codec.parse(_read(path), codec_base.Context(source=path))
    model = codec.model_of(obj)
    if getattr(model, 'render_encoding', '') == 'x360-opaque':
        return _project_x360_vehicle(path, outdir, obj, model)
    cap = bgv_mod.capability(obj)

    # **The first populated LOD, not every LOD.** A car declares up to five and
    # `model_scene` will build them all; exported together they are four whole
    # cars standing in the same place, and because a vehicle label carries no
    # `role[index]` prefix `gltf._role` returns "" for them, so they do not
    # even group in the outliner. That is a second cause of the reported
    # convergence, independent of the placements, and the same choice
    # `tools.fidelityaudit` records for a Generation 2/3 track's LOD units:
    # draw the detail the player sees and say what was left out.
    finest = bgvmodel.detail_lod(model) if model is not None else None
    detail = finest.level if finest is not None else None
    scene = (bgvmodel.model_scene(model, [detail])
             if model is not None and detail is not None else None)

    psp_stream_ids = []
    psp_return_why = ''
    if model is not None and getattr(model, 'render_encoding', '') == 'psp-ge':
        from . import pspvehiclereturn
        from ..codecs import bgvpsp
        from ..model import mesh as mesh_mod
        psp_ok, psp_return_why = pspvehiclereturn.writable(path, obj.source)
        if psp_ok:
            source_scene = bgvpsp.authoring_scene(model)
            scene = mesh_mod.Scene('PSP independent local static and weighted source streams')
            for i, geo in enumerate(source_scene.meshes):
                if not geo.triangles:
                    continue  # unreferenced source witnesses remain carried
                index = scene.add_mesh(geo)
                identity = dict(source_scene.mesh_extras_for(i))
                psp_stream_ids.append(identity['srcsdk.psp_stream'])
                # Mixed integer/string arrays are not Blender ID-property arrays.
                identity['srcsdk.psp_stream'] = json.dumps(identity['srcsdk.psp_stream'], separators=(',', ':'))
                scene.place(index, label=geo.name, extras=source_scene.extras_for(i), mesh_extras=identity)

    # **The car's own paint, and only its own.** `previews` offers one track
    # per color palette and `glb_bytes` uses whichever labels the scene's
    # materials name — so `paint` becomes the body's `baseColorTexture` and
    # the alternative colors ride in `textures/` without any material
    # claiming them. The window and underside registers are never here: they
    # are `Data/Global.txd`'s, the bundle says so, and a test asserts no
    # non-LOCAL name reaches this folder.
    images = {}
    for track in (codec.previews(obj).get(preview_mod.IMAGE) or ()):
        if getattr(track, "rgba", None) and getattr(track, "viewable", False):
            images[track.label] = track
    glb = b""
    if scene is not None and scene.meshes:
        glb = gltf_mod.glb_bytes(scene, textures=images, source_name=stem)
    # **View-only in the bundle, and the limit is this route's, not the
    # format's.** A `.bgv` raster round-trips byte-exactly through `bgvwrite`
    # because it is carried, and the bundle's own return route —
    # `tools.vehicleimport` into `model.vehicleedit.apply` — reads the record
    # and the source file. It never opens a texture PNG, and nothing on the
    # vehicle side consumes the add-on's `edited_file` row the way
    # `tools.trackimport` does for a track's rasters. So a PNG *here* is a
    # picture of the skin rather than the skin.
    #
    # **The skin itself is a different question and the answer is yes**, which
    # is why the old reason ("no encoder writes a CGtTexture back from
    # pixels") had to go: `model.vehicleskin` plans a car's own skin and
    # `codecs.bgv`'s texture provider writes it, certified over 3,127 files
    # (RC-T1). MEASURED 2026-09-10 on `CAR1-pixels.BGV`, 434,176 B: a painted
    # PNG with its `edited_file` row left the imported file byte-identical to
    # the source (`5b7f5fa709c390a6` with and without the paint), while one
    # index moved through the skin route changed it (`aa67fb013522fcb3`, 1
    # substitution, 1 byte). `editable` therefore stays False on this index —
    # it is measured about this door — and the reason now says which door is
    # open. Exporting the PNG unmarked would invite an edit that cannot
    # return by this one.
    texture_payloads, texture_index = textureedit.project(
        {}, view_only=list(images.values()),
        reason=_gen23_paint_note(model))

    hull = bgvmodel.hull_of(model) if model is not None else None

    unavailable = {}
    if not glb:
        # **The codec's own answer, with its own reason.** On PS2 this branch
        # is never taken: 1,095 of 1,095 yield meshes. Everywhere else it
        # always is — PSP 827, Xbox 425, Xbox 360 268 — because only PS2
        # records a DMA chain, which is the same platform fact the Generation
        # 2/3 *track* reader already measured.
        # `Answer.why`, read with no default on purpose: a `getattr` fallback
        # here would turn "the capability had no answer" into a plausible
        # sentence, which is the failure `theme.colour` is not allowed either.
        why = (cap.stage(cap_mod.PROJECT).why if model is not None
               else "this vehicle's payload did not decode as CB4VehicleData")
        unavailable["geometry"] = bundle_mod.unavailable_entry(
            why, bundle_mod.UNSUPPORTED, word="UNSUPPORTED")

    # **Declared, never localized — and the entry is computed, not asserted.**
    # A Generation 2/3 car's paint is its own and its glass is not: the window
    # registers select a resource by *name* out of `Data/Global.txd`, which
    # belongs to the build. Baking a copy in would make the bundle
    # self-contained by inventing ownership the engine does not give it.
    #
    # This used to be written unconditionally and said the paint "has no
    # exporter here yet", which stopped being true the moment one existed --
    # the third `unavailable` entry in this file to be a claim with no way to
    # stay true, after the Generation 2/3 collision and replay-camera ones. So
    # both halves are asked: what did *not* reach the bundle, and why, in the
    # words of the module that grades the owner.
    provenance = list(bgv_mod.render_resources(obj))
    shared = [r for r in provenance
              if r.ownership in (renderresource.SHARED, renderresource.GLOBAL)]
    unresolved = [r for r in provenance
                  if r.ownership in (renderresource.UNREAD, renderresource.UNKNOWN)]
    named = set(model.material_names) if model is not None else set()
    absent = [r for r in shared if r.name in named]
    native = getattr(model, "render_encoding", "unknown") != "ps2-dma"
    if not images:
        paint = cap.category("paint")
        why = (paint.detail if native and paint is not None else
               "this vehicle's payload states no readable raster of its own, "
               "so there is no local texture to export")
        if absent:
            why += "; " + _shared_sentence(absent)
        unavailable["textures"] = bundle_mod.unavailable_entry(
            why, bundle_mod.UNSUPPORTED, word="UNREAD" if native else "ABSENT")
    # Only measured shared/global resources carry ownership warnings. An
    # unresolved native appearance record must not acquire the PS2 owner.
    shared_index = [{
        "name": res.name,
        "owner": res.source,
        "ownership": res.ownership,
        "reason": "a build-wide resource this vehicle names and does not own. "
                  "The material carries the name and deliberately no image: "
                  "copying the pixels in would invent ownership the engine "
                  "does not give this file.",
    } for res in absent]
    shared_index.extend({
        "name": res.name, "owner": res.source, "ownership": res.ownership,
        "reason": res.evidence,
    } for res in unresolved)
    # **Every level is carried, and only the finest is in `geometry.glb`.**
    # This used to be an `unavailable` entry saying the coarser levels were
    # "left out on purpose" — true of the viewport and false of the asset,
    # which is what the closure brief calls hiding data because the default
    # view does not need it. They travel as their own payloads instead, and
    # `blender.scenebuild` puts each in a hidden collection, so a person can
    # inspect the whole vehicle and still open a car that looks like one car.
    #
    # They carry **no placement identity**: `maWheelMatrices` and
    # `maBodyPartMatrices` belong to the car rather than to a level, so a
    # second level claiming the same slots is the duplicate identity
    # `blender.sceneread` refuses. See `bgvmodel.detail_scene`.
    spare = ([l.level for l in model.populated_lods if l.level != detail]
             if model is not None else [])
    detail_payloads = {}
    for level in spare:
        scene_n = bgvmodel.detail_scene(model, level)
        if scene_n is None or not scene_n.meshes:
            continue
        detail_payloads[level] = gltf_mod.glb_bytes(
            scene_n, textures=images,
            source_name="%s_lod%d" % (stem, level))
    # **The rig is exported, and what is left out is the state rather than
    # the structure.** Two earlier versions of this entry were claims with no
    # way to stay true — "crash deformation is not exported yet", then "the
    # 6,208-byte deformation half is carried" — and both stopped being true
    # the moment something read the bytes. What is exported is the whole graph
    # (`bundle.VEHICLE_RIG`); what is not, and cannot be, is the deformed
    # pose: `CB4VehicleParams` holds `maMainAnimBoneMatrices`,
    # `marHingeAngles`, `marBodyPartDamage` and the four energy arrays, it is
    # 9,120 bytes of runtime state, and **it is in no file**. So a Blender
    # scene is a rest pose with its constraints, never a recorded crash.
    rig_doc = _rig_document(model, hull)
    if rig_doc is not None and not rig_doc.get("bones")             and not rig_doc.get("refused"):
        # **A Generation 2 car has tag points and no bone arrays this SDK has
        # located**, so it gets a rig payload with no armature in it — and the
        # bundle has to say which of the two states that is. The tags
        # themselves prove a rig exists: every one of their bone indices is
        # below nineteen.
        unavailable["deformation rig"] = bundle_mod.unavailable_entry(
            "This car's tag points name bones 0..18, so it has a nineteen-bone "
            "rig — and the Generation 2 header's 4,848-byte tail was searched "
            "exhaustively for the two matrix arrays that would let one be "
            "built, without finding them. The lights, exhausts and axle "
            "centers are exported; the armature is not.",
            bundle_mod.UNSUPPORTED, word="UNSUPPORTED")
    if rig_doc is not None and rig_doc.get("refused"):
        unavailable["deformation rig"] = bundle_mod.unavailable_entry(
            "This car's bone rig could not be read: %s. Everything else about "
            "the car is unaffected." % rig_doc["refused"],
            bundle_mod.UNAVAILABLE, word="UNAVAILABLE")
    elif rig_doc is None:
        unavailable["deformation rig"] = bundle_mod.unavailable_entry(
            "This layout states no bone rig that the SDK reads, so there is "
            "no armature to build. Generation 3 states one at +%d and it is "
            "exported." % bgvmodel.GEN3_RIG_BEGIN, bundle_mod.UNSUPPORTED,
            word="UNSUPPORTED")
    # **The damage subsystem's authored half is in the scene; only the state
    # is not.** This entry used to be the whole of what a vehicle bundle said
    # about damage, which left the outliner showing a marker called
    # `NotInThisAsset.damage state` beside a rig, six hinge axes and six hinge
    # limits it had exported and never mentioned. A reader could not tell
    # *"this car has no damage model"* from *"the current dent depth is a
    # per-frame float"*, and only the second is true.
    #
    # So the entry now names the inputs it is the absence of, and the counts
    # come from the model rather than from prose — a sentence claiming six
    # hinges on a car with none is the class of claim this exporter has had to
    # correct four times.
    n_hinges = len([a for a in (getattr(model, "hinge_axes", None) or ())][
        :max(0, model.num_body_parts)]) if model is not None else 0
    unavailable["damage state"] = bundle_mod.unavailable_entry(
        "How damaged a car IS lives in CB4VehicleParams — the animated bone "
        "matrices, the current hinge angles, the per-part damage and fatigue, "
        "and the four deformation energy arrays. That is 9,120 bytes the "
        "engine builds per frame, and **no file contains it**, so nothing "
        "here could export it and no damaged mesh set exists to export "
        "instead. What damage acts *on* is authored, and this car states %s."
        % _damage_inputs(model, rig_doc, n_hinges),
        bundle_mod.EMPTY, word="UNAVAILABLE")
    # **The collision hull travels as its own payload, not as a mesh in the
    # body.** `bundle.COLLISION_GEOMETRY` is the container's existing slot for
    # exactly this and `blender.scenebuild` already imports it into a
    # `Collision` collection, wireframe and `hide_render` — so a car's hull is
    # toggleable by the same control a track's is, with no Blender change and
    # no second convention. Putting it in `geometry.glb` would make it a
    # surface the viewport draws and the scene frames itself on.
    hull_scene = bgvmodel.hull_scene(model) if model is not None else None
    if hull_scene is not None:
        pass                                    # emitted with `payloads` below
    elif model is not None and model.family == bgvmodel.GEN3:
        unavailable["collision"] = bundle_mod.unavailable_entry(
            "mbHullExists is %r on this file, so it states no convex hull. "
            "The field is read and the answer is no — this car has no "
            "collision shape, rather than one nobody could read."
            % model.hull_exists, bundle_mod.EMPTY, word="ABSENT")
    else:
        unavailable["collision"] = bundle_mod.unavailable_entry(
            "This exporter's collision path is written against "
            "CB4ConvexHullVehicle, which Generation 2 does not carry — an "
            "exhaustive search of 588 writable files found none, and "
            "Generation 3 states one at +%d and it is exported, so that "
            "search had a template rather than being an open question. "
            "**Corrected 2026-09-03**: this used to say *the Generation 2 "
            "header has no mHull member that this SDK has located*, which is "
            "refuted. Burnout 3 carries its own 1,536-byte CB3ConvexHull at "
            "payload +4192 — located 2026-08-29, decoded by "
            "codecs.bgvmodel.hull_of, generated by model.vehiclehullgen — "
            "so the absence here is this exporter's and not the format's: an "
            "implementation limitation, not a proven negative."
            % bgvmodel.GEN3_HULL,
            bundle_mod.UNSUPPORTED, word="UNSUPPORTED")

    # **The record, or the reason there is none — computed, never asserted.**
    # An `unavailable` entry written unconditionally is a claim with no way to
    # stay true, which this exporter has already had to correct twice (the
    # Generation 2/3 collision and replay-camera entries). So `bgvwrite.writable`
    # is asked per file and its own sentence is carried.
    payloads = {}
    if hull_scene is not None:
        payloads[bundle_mod.COLLISION_GEOMETRY] = gltf_mod.glb_bytes(
            hull_scene, source_name=stem + "_hull")
    if rig_doc is not None:
        payloads[bundle_mod.VEHICLE_RIG] = json.dumps(
            rig_doc, separators=(",", ":"), allow_nan=False).encode("utf-8")
    writable, why_not = bgvwrite.writable(obj)
    record = None
    if writable:
        record = vehicleedit.record_of(obj, os.path.basename(path))
        payloads[bundle_mod.VEHICLE_DATA] = json.dumps(
            record, separators=(",", ":"), allow_nan=False).encode("utf-8")
    else:
        # Without the record nothing can be written back, so the bundle says
        # so once, in the writer's words, rather than letting a user find out
        # at apply time. *Enabled implies appliable*, stated in a document.
        unavailable["vehicle record"] = bundle_mod.unavailable_entry(
            why_not, bundle_mod.UNSUPPORTED, word="UNSUPPORTED")

    # **The placements a person can move, drawn where the car has them.** A
    # wheel is not a mesh of its own — it is a placement of a shared mesh
    # through a matrix — so these are the same empties a Generation 0 car
    # gets, and `model.vehicleedit.PROJECTION` decides which of them may be
    # edited. Generation 2 has no matrix arrays at all and gets none.
    # **Both generations, since the Generation 2 arrays were located.** The
    # earlier version of this branch was Generation 3 only and said, in an
    # `unavailable` entry, that "the Generation 2 layout has no
    # maWheelMatrices or maBodyPartMatrices — the placements are not in the
    # file". They are: +2944 and +3328. The entry is gone rather than reworded,
    # because it was a claim about the format and the format was measured.
    placements = {}
    if model is not None:
        for group, rows in (("wheels", model.wheel_matrices),
                            ("body_parts", model.body_part_matrices)):
            placements[group] = [
                {"index": i, "matrix": _matrix_row(m), "editable": True}
                for i, m in enumerate(rows) if m is not None]
        # **What a body part IS, and how far it swings.** `maeBodyPartType`
        # names it out of `EVehicleBodyPart` and the hinge pair states the
        # constraint the engine deforms it under. Read-only, and carried on
        # the placement row rather than in a second list, so a reader that has
        # the placement has the identity — and so nothing has to join two
        # arrays by index a second time.
        types = getattr(model, "body_part_types", None) or []
        axes = getattr(model, "hinge_axes", None) or []
        angles = getattr(model, "hinge_max_angles", None) or []
        for row in placements.get("body_parts", ()):
            k = row["index"]
            if k < len(types):
                row["part_type"] = bgvmodel.body_part_type_name(types[k])
            if k < len(axes) and k < len(angles):
                row["hinge"] = {
                    "axis": bgvmodel.HINGE_AXES.get(axes[k], axes[k]),
                    "max_angle": round(float(angles[k]), 4),
                    "unit": bgvmodel.HINGE_ANGLE_UNIT,
                }

    # **The wheel speed variants are carried, one payload per slot.** Two
    # earlier versions of this were `unavailable` entries — first saying a
    # surplus placement "has no geometry in the scene", then saying the
    # variants were left out on purpose. The first was the wrong question and
    # the second was the right answer to *"what should the viewport draw?"*
    # and the wrong answer to *"why does this car carry three wheels?"*, which
    # is the question an author actually has.
    #
    # `RenderVehicle` indexes `mapWheelObject` by `|marWheelSpeeds[i]|` at 25
    # and 50, so each surplus slot is the same wheel pre-blurred for one speed
    # band. Each is drawn at the same transforms as the resting wheel, in its
    # own hidden collection named for its band — present and explained rather
    # than absent and described.
    variant_payloads = {}
    variants = bgvmodel.wheel_speed_variants(model) if model is not None else []
    for slot in variants:
        scene_v = bgvmodel.wheel_variant_scene(model, slot)
        if scene_v is None or not scene_v.meshes:
            continue
        variant_payloads[slot] = gltf_mod.glb_bytes(
            scene_v, textures=images,
            source_name="%s_wheelspeed%d" % (stem, slot))

    # **The two shadow proxies, decoded for the first time.** They are
    # `CB4VehicleObject` records reached from the header rather than from a
    # LOD slot, which is why the LOD walk never produced them and why nothing
    # in this project drew them: 2,037 corpus vehicles declare a pair and 972
    # of them yield geometry — 81,550 triangles with no consumer.
    #
    # Which pointer holds them is a **version** question. See
    # `bgvmodel.SHADOW_SLOTS`: 0x1F inserted `mpTextureColourOverlay` at +100
    # and displaced both shadow words, and both debug witnesses are 0x1F
    # builds, so their declaration describes one of the two layouts.
    shadow_scene = bgvmodel.shadow_scene(model) if model is not None else None
    shadow_blob = b""
    if shadow_scene is not None and shadow_scene.meshes:
        shadow_blob = gltf_mod.glb_bytes(shadow_scene, textures=images,
                                         source_name=stem + "_shadow")

    # The three populations that are drawn and not authored. Each is its own
    # file so the add-on can hide a whole concern with one control and so a
    # reader can see from a directory listing what a car carries.
    for level, blob in sorted(detail_payloads.items()):
        payloads["%s/lod%d.glb" % (bundle_mod.VEHICLE_DETAIL, level)] = blob
    for slot, blob in sorted(variant_payloads.items()):
        payloads["%s/slot%d.glb"
                 % (bundle_mod.VEHICLE_WHEEL_SPEED, slot)] = blob
    if shadow_blob:
        payloads[bundle_mod.VEHICLE_SHADOW] = shadow_blob

    objects = [o for _l, o in model.objects()] if model is not None else []
    doc = {
        "kind": "vehicle",
        "name": stem.upper(),
        "source": os.path.basename(path),
        "projected_from": cap.platform or "",
        "revision": {
            "generation": "gen23",
            "schema": "CB4VehicleData",
            "version": "0x%02X" % obj.version,
            "family": (model.family if model is not None else None),
        },
        "counts": {
            "meshes": len(scene.meshes) if scene else 0,
            # **A mesh is not an object.** A wheel is one mesh drawn once per
            # matrix, so a car with 51 meshes arrives in Blender as 66
            # objects; without this the only number a consumer could compare
            # an import against was the wrong one. The track bundle has
            # carried `placements` for exactly this reason since instances
            # landed.
            "placements": len(scene.instances) if scene else 0,
            "triangles": scene.triangle_count() if scene else 0,
            "vertices": scene.vertex_count() if scene else 0,
            "lods": len(model.populated_lods) if model is not None else 0,
            "objects": len(objects),
            # **What the bundle holds, never what the header declares.** These
            # were `mn8NumWheels` and `mn8NumBodyParts`, so a Generation 2 car
            # -- whose header has no matrix arrays — reported "4 wheels
            # exported" while carrying no wheel placement at all. The declared
            # counts are still stated, in `logical`, where they are a fact
            # about the file rather than a claim about the package.
            "body_parts": len(placements.get("body_parts", [])),
            "wheels": len(placements.get("wheels", [])),
            "materials": len(model.material_names) if model is not None else 0,
            "textures": len(texture_index),
            "collision_vertices": len(hull.vertices) if hull else 0,
            "collision_faces": len(hull.faces) if hull else 0,
            "collision_edges": len(hull.edges) if hull else 0,
            "bones": len(rig_doc["bones"]) if rig_doc else 0,
            "tag_points": len(rig_doc["tags"]) if rig_doc else 0,
            # **The three populations that are carried and not drawn by
            # default.** They were `unavailable` entries until this sprint,
            # which is why nothing counted them and why a reader comparing an
            # import against the manifest could not tell a hidden collection
            # from a missing one.
            "detail_levels": len(detail_payloads),
            "wheel_speed_variants": len(variant_payloads),
            "shadow_meshes": (len(shadow_scene.meshes)
                              if shadow_scene is not None else 0),
            "payloads": (sum(len(s["payloads"])
                             for s in rig_doc["payload_sets"])
                         if rig_doc else 0),
        },
        "logical": {
            "source_file": os.path.basename(path),
            "version": "0x%02X" % obj.version,
            "big_endian": bool(obj.big_endian),
            "compressed": bool(obj.compressed),
            "wheel_radius": (round(float(model.wheel_radius), 4)
                             if model is not None else 0.0),
            "object_radius": (round(float(model.object_radius), 4)
                              if model is not None else 0.0),
            # **The record is the authority and these are the view.** The
            # matrices here are rounded to the bundle's four-place quantum so
            # `model.trackedit`'s tolerance still applies; `vehicle.json` holds
            # them at full precision, and `blender.sceneread` writes a moved
            # translation into *that* — so a placement nobody touched keeps
            # the file's own bits rather than the display copy's.
            "wheels": placements.get("wheels", []),
            "body_parts": placements.get("body_parts", []),
            # **What each carried-and-hidden payload is, named here rather
            # than parsed from a filename.** `blender.scenebuild` builds one
            # collection per row and takes the label from this list, so the
            # word a user reads in the outliner and the reason the SDK holds
            # are the same string — the drift `bundle.label_for` already
            # exists to prevent, applied to detail and to wheel speed.
            "detail_levels": [
                {"level": level,
                 "file": "%s/lod%d.glb" % (bundle_mod.VEHICLE_DETAIL, level),
                 "finest": False,
                 "why": "the same car with fewer triangles, drawn at "
                        "distance. Hidden so the default scene is one car."}
                for level in sorted(detail_payloads)],
            "detail_shown": detail,
            "wheel_speed_variants": [
                {"slot": slot,
                 "file": "%s/slot%d.glb" % (bundle_mod.VEHICLE_WHEEL_SPEED,
                                            slot),
                 "from_speed": dict(bgvmodel.WHEEL_SPEED_BANDS).get(slot),
                 "why": "mapWheelObject[%d]: the same wheel pre-blurred, "
                        "selected by |marWheelSpeeds[i]| at or above %s. "
                        "Hidden so each arch holds one wheel."
                        % (slot,
                           dict(bgvmodel.WHEEL_SPEED_BANDS).get(slot))}
                for slot in sorted(variant_payloads)],
            "shadow": ({
                "file": bundle_mod.VEHICLE_SHADOW,
                "roles": sorted(bgvmodel.shadow_objects(model)),
                "slots": list(bgvmodel.SHADOW_SLOTS.get(model.version, ())),
                "why": "the flattened proxies the engine projects under the "
                       "car, reached from the header rather than from a LOD "
                       "slot. Hidden because a shadow is the car's own "
                       "silhouette at the car's own place.",
            } if shadow_blob else None),
            # The header's own counts, kept apart from the placements above
            # because the two disagree on Generation 2 and that disagreement
            # is a fact about the layout rather than a hole in the export.
            "declared_wheels": model.num_wheels if model is not None else 0,
            "declared_body_parts": (model.num_body_parts
                                    if model is not None else 0),
            "record": bundle_mod.VEHICLE_DATA if record is not None else "",
            # **The hull's skinning, which is the join between collision and
            # damage.** Each hull vertex names two of the 19 main bones and
            # the weights it takes from them, so the shape the physics
            # collides deforms with the body rather than beside it. Read-only:
            # `bgvwrite` carries these bytes and nothing packs them back, so
            # this is stated where a reader can see it and is deliberately not
            # in `vehicle.json`, which holds only what the writer writes.
            # **The rig, named here and carried in its own file.** The
            # manifest says what is in the graph so a reader can see the
            # subsystem exists without opening a second document, and
            # `bundle.VEHICLE_RIG` holds it at full precision.
            "rig": ({
                "file": bundle_mod.VEHICLE_RIG,
                "type": rig_doc["rig_type_name"],
                "bones": len(rig_doc["bones"]),
                "body_parts": len(rig_doc["body_parts"]),
                "wheels": len(rig_doc["wheels"]),
                "tag_points": len(rig_doc["tags"]),
                "payload_sets": len(rig_doc["payload_sets"]),
                "skinned_collision_vertices": len(rig_doc["collision_skin"]),
                "refused": rig_doc["refused"],
                "editable": False,
            } if rig_doc else None),
            "collision": ({
                "flags": hull.flags,
                "vertices": len(hull.vertices),
                "faces": [list(f) for f in hull.faces],
                "edges": [list(e) for e in hull.edges],
                "bones": [list(b) for b in hull.bones],
                "weights": [[round(float(w), 6) for w in pair]
                            for pair in hull.weights],
                "bone_source": "maMainBoneMatrices",
                "editable": False,
            } if hull else None),
        },
        bundle_mod.TEXTURE_INDEX: texture_index,
        bundle_mod.SHARED_RESOURCES: shared_index,
        "unavailable": unavailable,
    }
    if model is not None and getattr(model, 'render_encoding', '') == 'psp-ge':
        if psp_stream_ids:
            doc['geometry_return'] = 'psp-ge-fixed-position-uv-2'
            doc['psp_streams'] = psp_stream_ids
            doc['geometry_purpose'] = 'Independent local static and weighted source streams; not an assembled car or a damaged pose.'
            doc['unavailable']['psp-native-edit-limit'] = 'Only source-stream vertex positions and UVs within original bounds return. Static and weighted draws are independent; topology, normals, materials, weights, rig, collision and runtime identity are carried.'
        else:
            doc['unavailable']['psp-native-edit-limit'] = psp_return_why
        doc['unavailable']['vehicle record'] = {'state': 'unsupported', 'why': 'PSP record fields, parts, tags, rig and runtime identity are carried. Bounded source-stream position/UV return is a separate operation.', 'word': 'UNSUPPORTED'}
        doc['unavailable']['deformation rig'] = {'state': 'unsupported', 'why': 'Raw PSP stream weights and palette references are decoded and carried; an authored rig, bone-role mapping and damaged pose are not established by this projection.', 'word': 'UNSUPPORTED'}
        doc['unavailable']['damage state'] = {'state': 'unsupported', 'why': 'Independent source streams do not establish a runtime damaged pose. Native weights, palettes, parts and deformation fields are carried.', 'word': 'UNSUPPORTED'}
        if doc['logical'].get('rig'):
            doc['logical']['rig']['type'] = None
        if doc['logical'].get('collision'):
            doc['logical']['collision']['bone_source'] = None

    if model is not None and getattr(model, 'render_encoding', '') == 'xbox-indexed24':
        from ..codecs import bgvxbox
        doc['geometry_return'] = 'xbox-indexed24-fixed-position-uv-1'
        doc['xbox_meshes'] = []
        doc['xbox_instance_counts'] = {}
        for lod in model.populated_lods:
            for ob in lod.objects():
                if ob.role == 'debris':
                    continue
                if not bgvmodel.placements_for(model, ob):
                    continue
                if ob.role == 'wheel' and ob.slot != 0:
                    continue
                for m in ob.meshes:
                    identity = [lod.level, ob.role, ob.slot, m.index]
                    doc['xbox_meshes'].append(identity)
                    doc['xbox_instance_counts']['/'.join(map(str, identity))] = len(bgvmodel.placements_for(model, ob))
        for lod in model.populated_lods:
            for ob in lod.wheels:
                if ob is None or ob.slot not in variant_payloads:
                    continue
                for m in ob.meshes:
                    identity = [lod.level, ob.role, ob.slot, m.index]
                    doc['xbox_meshes'].append(identity)
                    doc['xbox_instance_counts']['/'.join(map(str, identity))] = len(bgvmodel.wheel_placements(model))
        intact = bgvxbox.intact_scene(model, [detail])
        if intact.meshes:
            key = 'vehicle_detail/intact.glb'
            payloads[key] = gltf_mod.glb_bytes(intact, source_name=stem)
            doc['logical']['intact_variant'] = {'file': key, 'why': 'The undamaged whole-car draw alternative. Hidden to avoid drawing the panel representation twice.'}
            for lod in model.populated_lods:
                if lod.level == detail and lod.intact is not None:
                    for m in lod.intact.meshes:
                        identity = [lod.level, 'intact', 0, m.index]
                        doc['xbox_meshes'].append(identity)
                        doc['xbox_instance_counts']['/'.join(map(str, identity))] = 1
                    for ob in lod.wheels:
                        if ob is not None and ob.slot == 0:
                            for m in ob.meshes:
                                identity = [lod.level, ob.role, ob.slot, m.index]
                                key = '/'.join(map(str, identity))
                                doc['xbox_instance_counts'][key] += len(bgvmodel.placements_for(model, ob))
        doc['unavailable']['xbox-native-edit-limit'] = 'Native return edits positions and UVs within original object bounds. Topology, normals, shader/deformation streams, collision and runtime identity are carried.'
    doc["materials"] = model.material_names if model is not None else []
    if model is not None and getattr(model, 'render_encoding', '') in ('xbox-indexed24', 'psp-ge'):
        doc['projected_from'] = 'psp' if model.render_encoding == 'psp-ge' else 'xbox'
        doc['revision']['render_encoding'] = model.render_encoding
        for key in ('wheels', 'body_parts'):
            for row in doc.get('logical', {}).get(key, []):
                row['editable'] = False
    payloads.update(texture_payloads)
    return bundle_mod.write(outdir, doc, glb if glb else None,
                            payloads=payloads or None, source_file=path)


def _project_gen0_vehicle(path, outdir, **opts):
    """Generation 0 car: file-owned geometry and embedded rasters where present.

    The build dictionary supplies only texture names not held by the car. What it adds
    over a `.dff` is that the file *says* it is a car — `RaceCarHeader`
    declares a wheel count, a wheel radius and two bounding boxes — so this
    is the `vehicle` kind rather than `model`.
    """
    from ..codecs import pcf as pcf_mod
    from ..knowledge import resolve
    from ..model import textureedit

    stem = os.path.splitext(os.path.basename(path))[0]
    codec = pcf_mod.PcfCodec()
    car = codec.parse(_read(path), codec_base.Context(source=path))
    scene = codec.scene(car)

    names = export_mod.material_names(scene) if scene else []
    # **A Generation 0 car carries its own rasters**, unlike a `.dff`, so the
    # file is asked first and the build only fills what it does not hold.
    images = {t.label: t for t in codec.images(car) if t.rgba}
    for name, track in resolve.dictionary_images(path, names).items():
        images.setdefault(name, track)
    glb = b""
    if scene is not None and scene.meshes:
        glb = gltf_mod.glb_bytes(scene, textures=images, source_name=stem,
                                 blended=scene.material_alpha)
    texture_payloads, texture_index = textureedit.project(
        {}, view_only=list(images.values()),
        reason="this platform's car paint decodes and the SDK has no encoder "
               "for a Generation 0 car yet, so this PNG is a picture of the "
               "skin rather than the skin")

    unavailable = {}
    if scene is None or not scene.meshes:
        unavailable["geometry"] = bundle_mod.unavailable_entry(
            car.undecoded_reason
            or "this car's geometry did not decode", bundle_mod.UNSUPPORTED)
    unavailable["damage"] = bundle_mod.unavailable_entry(
        "Crash deformation is not exported yet.", bundle_mod.UNSUPPORTED)
    unavailable["collision"] = bundle_mod.unavailable_entry(
        "A car's collision shape is not read yet. Track collision is.",
        bundle_mod.UNSUPPORTED)
    unavailable["handling"] = bundle_mod.unavailable_entry(
        "Generation 0 handling lives in a sibling `.cfg`; codecs.carcfg "
        "decodes its declared keys, but this geometry bundle does not edit it.", bundle_mod.UNSUPPORTED)

    lo = car.model_bbox[3:6] if car.model_bbox else (0, 0, 0)
    hi = car.model_bbox[0:3] if car.model_bbox else (0, 0, 0)
    from ..codecs import pcfwrite as pcfwrite_mod
    pcfwrite_ok = pcfwrite_mod.writable(car)[0]
    doc = {
        "kind": "vehicle",
        "name": stem.upper(),
        "source": os.path.basename(path),
        "projected_from": car.platform,
        "revision": {"generation": "gen0", "schema": "RaceCarHeader"},
        "pcf_meshes": [[m.group, m.atomic_index, m.mesh_index]
                       for m in car.decoded()],
        "geometry_return": ("b1-ps2-fixed-positions-1" if car.platform == "ps2" else
                            "b1-gc-fixed-position-uv-1" if car.platform == "gc" and pcfwrite_ok else ""),
        "materials": names,
        "counts": {
            "meshes": len(scene.meshes) if scene else 0,
            "triangles": scene.triangle_count() if scene else 0,
            "vertices": scene.vertex_count() if scene else 0,
            "materials": len(names),
            "atomics": car.atomics,
            "wheels": car.num_wheels(),
            "textures": len(texture_index),
        },
        "logical": {
            "source_file": os.path.basename(path),
            "bounds": {"min": [round(float(v), 4) for v in lo],
                       "max": [round(float(v), 4) for v in hi]},
            "wheel_radius": round(float(car.wheel_radius), 4),
            "wheels": car.num_wheels(),
        },
        bundle_mod.TEXTURE_INDEX: texture_index,
        "unavailable": unavailable,
    }
    return bundle_mod.write(outdir, doc, glb if glb else None,
                            payloads=texture_payloads, source_file=path)


# ---------------------------------------------------------------------------
# The traffic library
# ---------------------------------------------------------------------------
def _project_traffic_library(path, outdir, **opts):
    """Project a `.TRA` into a bundle: the fleet, and what may be changed.

    **The fourth kind, and it cost one function and one registry entry** --
    which is the claim `assetkind` and `model.bundle` have been making since
    the vehicle went second, tested a third time here.

    What is deliberately different from the other three: the manifest carries
    the file's **capability**, per stage and per field category, because a
    `.TRA` is five different things depending on which of two formats it is
    and which revision it declares. A bundle that said only *"traffic
    library"* would let a Burnout 1 bundle and a Burnout 2 bundle look alike
    when one of them has no editable property at all.
    """
    from ..codecs import tra as tra_mod
    from ..model import assetcapability as cap_mod, textureedit

    stem = os.path.splitext(os.path.basename(path))[0]
    codec = tra_mod.TraCodec()
    lib = codec.parse(_read(path), codec_base.Context(source=path))
    cap = tra_mod.capability(lib)
    scene = codec.scene(lib)

    # **The textures are inside the file and the exporter was not asking.**
    # `glb_bytes` takes `{material name: ImageTrack}` and every mesh now names
    # the texture the record selects, so the two halves join by the engine's
    # own name and nothing here parses one.
    images = {t.label: t for t in tra_mod.texture_images(lib) if t.rgba}
    glb = b""
    if scene is not None and scene.meshes:
        glb = gltf_mod.glb_bytes(scene, textures=images, source_name=stem,
                                 blended=scene.material_alpha)
    # **View-only, and the reason is this format's rather than a platform's.**
    # `model.pixels` re-encodes an 8 bpp PS2 raster byte-exact, so the missing
    # piece is not an encoder: it is a `RasterSite` producer for `.TRA` and a
    # bundle importer, neither of which exists. Printing the usual "no encoder
    # for this platform" sentence would send a reader to look for something
    # that has been written since 2026-08-04.
    texture_payloads, texture_index = textureedit.project(
        {}, view_only=list(images.values()),
        reason="the pixels decode and re-encode, and nothing reads a `.TRA` "
               "bundle back into the game yet — so this PNG is a picture of "
               "the texture rather than the texture")

    unavailable = {}
    if not (scene and scene.meshes):
        unavailable["geometry"] = bundle_mod.unavailable_entry(
            cap.stage(cap_mod.PROJECT).why
            or "no geometry decoded from this file",
            bundle_mod.UNSUPPORTED)
    # **A category the bundle DELIVERS may not also be declared unavailable.**
    # `unavailable` answers *"is it in this package?"* and `capability` answers
    # *"can you change it?"*; writing the second into the first made this
    # bundle say `geometry: the SDK has not modelled this` while shipping 157
    # meshes, and `model.bundle.COVERS` then propagated that onto `materials`
    # and `textures` as *"see geometry"*. The write-side limit is not lost --
    # it travels in `capability.categories`, in full, which is where it means
    # what it says. Third instance of an unconditional `unavailable` entry
    # that had no way to stay true.
    delivered = set()
    if scene and scene.meshes:
        delivered.add("geometry")
    if texture_index:
        delivered.add("textures")
    # **Every other category that is not authored is named with its reason.**
    # Not omitted: a bundle that silently lacks the tag array is
    # indistinguishable from a traffic library that has none, and one of those
    # is Burnout 1.
    for c in cap.categories:
        if c.kind == cap_mod.AUTHORED or c.name in delivered:
            continue
        meaning, _next_step = cap_mod.KIND_MEANING[c.kind]
        state = (bundle_mod.OMITTED if c.kind == cap_mod.ABSENT
                 else bundle_mod.UNSUPPORTED)
        unavailable[c.name] = bundle_mod.unavailable_entry(
            "%s — %s" % (meaning, c.detail), state)

    models = []
    for m in lib.populated_models:
        row = {"index": m.index, "name": m.short_name}
        if lib.generation == 1:
            row.update({
                "vehicle_id": m.vehicle_id,
                "vehicle_class": m.vehicle_class,
                "texture": m.texture_name,
                "radius": round(float(m.radius), 4),
                "wheels": m.num_wheels,
                "glass_opacity": round(float(m.glass_opacity), 4),
                "wheel_matrices": [_matrix_row(x)
                                   for x in (m.wheel_matrices or ())[:m.num_wheels]
                                   if x is not None],
                "flying_matrices": [_matrix_row(x)
                                    for x in (m.flying_matrices or ())[:m.num_flying_objects[0]]
                                    if x is not None],
            })
        else:
            row.update({"clump_high": m.high, "clump_low": m.low,
                        "atomics": len(m.atomics)})
        models.append(row)

    # **The fleet's shape, in the file's own vocabulary.** `EB2VehicleType`
    # names every slot `<CLASS>_<VARIANT>`, so the grouping is Criterion's and
    # not a taxonomy invented here; a Generation 0 slot has no such enumerator
    # and gets one flat group rather than a fabricated class.
    classes = collections.OrderedDict()
    for m in lib.populated_models:
        key = m.vehicle_class if lib.generation == 1 else "MODEL"
        classes.setdefault(key, []).append(m.short_name)
    fleet = [{"class": name, "models": members} for name, members in
             classes.items()]

    doc = {
        "kind": "traffic-library",
        "name": stem.upper(),
        "source": os.path.basename(path),
        "projected_from": cap.platform.lower() or "ps2",
        # **Provenance the exporter cannot ignore.** A `.TRA` from one variant
        # is not portable to another — Generation 0 and Generation 1 are
        # different formats, and the three Generation 1 families disagree about
        # what decodes — so the variant travels with the bundle rather than
        # being re-derived from a platform name on the way back.
        "variant": {
            "format": cap.format,
            "id": cap.variant,
            "title": cap.title,
            "platform": cap.platform,
            "generation": lib.generation,
            "revision": ("0x%04X" % lib.revision if lib.generation == 1
                         else None),
        },
        "capability": {
            "stages": collections.OrderedDict(
                (name, answer.ok) for name, answer in cap.stages),
            "why": cap.why,
            "authorable": [c.name for c in cap.authorable],
            "categories": collections.OrderedDict(
                (c.name, {"kind": c.kind, "detail": c.detail})
                for c in cap.categories),
        },
        "counts": {
            "slots": len(lib.models),
            "populated": len(lib.populated_models),
            "classes": len(classes),
            "meshes": len(scene.meshes) if scene else 0,
            "triangles": scene.triangle_count() if scene else 0,
            "placements": len(scene.placements()) if scene else 0,
            "materials": len(export_mod.material_names(scene)) if scene else 0,
            "textures": len(texture_index),
        },
        "logical": {
            "source_file": os.path.basename(path),
            "load_base": lib.base,
            # **The outliner's shape, projected rather than left to the
            # add-on.** `blender.scenebuild` nests what it reads here; a second
            # copy of `EB2VehicleType`'s grouping inside the add-on would go
            # stale the first time a slot moved.
            "fleet": fleet,
            "shared_wheel_texture": tra_mod.wheel_texture_name(lib),
            "models": models,
        },
        bundle_mod.TEXTURE_INDEX: texture_index,
        "unavailable": unavailable,
    }
    payloads = dict(texture_payloads)
    return bundle_mod.write(outdir, doc, glb if glb else None,
                            payloads=payloads, source_file=path)


# ---------------------------------------------------------------------------
# The registry
# ---------------------------------------------------------------------------
#: Asset kind → projection. **Adding a kind is one entry.** Everything the
#: container does — the suffix, the manifest, the required fields, the Blender
#: importer, the Explorer's export button — already works for whatever is in
#: here, because none of it was ever about tracks.
PROJECTIONS = collections.OrderedDict([
    ("track", _project_track),
    ("vehicle", _project_vehicle),
    ("model", _project_model),
    ("traffic-library", _project_traffic_library),
])

#: Kinds that reach a bundle **through another kind's projection**, and how.
#:
#: A crash junction is not projected from its `.bgd`. It is a *place* inside a
#: track — it reuses that track's world, and the loader selects it by layer --
#: so it arrives by exporting the host track at layer 5. Registering it as its
#: own projection would have produced a bundle with a junction's triggers and
#: no world to put them in.
VIA = {
    "crash-junction": ("track", "export the host track at gameplay layer 5; "
                       "a junction has no world of its own on any platform"),
    "replay-cameras": ("track", "a track's `.bcd` sets travel inside its "
                       "bundle, one collection per game mode"),
}


def projectable():
    """Kinds that can reach a bundle today."""
    return [k for k in assetkind.kinds() if k.id in PROJECTIONS]


def unprojected():
    """Kinds that cannot, each with what is stopping it.

    Reported rather than left implicit: a kind with no projection is a kind no
    user can open in any frontend, and that is a capability gap rather than a
    design decision.
    """
    out = collections.OrderedDict()
    for kind in assetkind.kinds():
        if kind.id in PROJECTIONS or kind.id in VIA:
            continue
        out[kind.id] = kind.blocker() or "no projection is registered"
    return out


def indirect():
    """Kinds that reach a bundle through another kind's projection."""
    return collections.OrderedDict(
        (kid, "via the %s bundle: %s" % (host, why))
        for kid, (host, why) in VIA.items())


def build(path, outdir, **opts):
    """Project `path` into a bundle at `outdir`. Returns the document."""
    kind = classify(path)
    if not kind:
        raise NoProjection(
            "%s is not the root of any asset kind the SDK knows. Roots are: %s"
            % (os.path.basename(path),
               ", ".join(sorted({e for k in assetkind.kinds()
                                 for e in k.root}))))
    projection = PROJECTIONS.get(kind)
    if projection is None:
        if kind in VIA:
            host, why = VIA[kind]
            raise NoProjection(
                "%s is a %s, which travels inside the %s bundle rather than "
                "having one of its own: %s"
                % (os.path.basename(path), kind, host, why))
        blocker = unprojected().get(kind, "")
        raise NoProjection(
            "%s is a %s and nothing projects that kind yet%s"
            % (os.path.basename(path), kind,
               " — %s" % blocker if blocker else ""))
    return projection(path, outdir, **opts)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Project a Burnout asset into a bundle for Blender.")
    ap.add_argument("asset", nargs="?", help="the file a user opens")
    ap.add_argument("outdir", nargs="?", help="where to write the bundle")
    ap.add_argument("--kinds", action="store_true",
                    help="which asset kinds can and cannot be projected")
    args = ap.parse_args(argv)

    if args.kinds or not args.asset:
        print("PROJECTABLE")
        for kind in projectable():
            print("  %-18s %-22s %s"
                  % (kind.id, kind.label, " ".join(kind.root)))
        print()
        print("CARRIED BY ANOTHER KIND'S BUNDLE")
        for kid, how in indirect().items():
            print("  %-18s %s" % (kid, how[:62]))
        print()
        print("NOT PROJECTED")
        for kid, blocker in unprojected().items():
            print("  %-18s %s" % (kid, blocker[:60]))
        return 0 if args.kinds else 2

    outdir = args.outdir
    if not outdir:
        print("name an output directory")
        return 2
    if not os.path.basename(os.path.normpath(outdir)).lower().endswith(
            bundle_mod.SUFFIX):
        stem = os.path.splitext(os.path.basename(args.asset))[0].upper()
        outdir = bundle_mod.path_for(outdir, stem)

    doc = build(args.asset, outdir)
    print("wrote %s" % outdir)
    print()
    # **The same report the Explorer shows.** Two renderers is how the CLI came
    # to print raw `unavailable` values — which stopped being strings when
    # they learned to carry their own state, and would have raised here.
    for line in bundle_mod.report_lines(doc):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
