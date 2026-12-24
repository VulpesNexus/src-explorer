r"""
srcsdk.model.bundle — the interchange container, and its only owner.

    APTL.srcasset/
      asset.json      what this is, what it holds, and what could not be read
      geometry.glb    meshes, materials, UVs, vertex color, embedded PNGs

**One container, and the kind is data.** A bundle is how the SDK hands an asset
to something that is not the SDK — Blender today, anything tomorrow — and the
frontend never learns what a `.psw`, `.bgd`, `.rcx` or `.bcd` is.

Why this module exists
----------------------
The container had **two names and no owner**. `.criteriontrack` shipped in the
exporter, the importer, the Blender addon and the viewport; `.srctrack` was
written in `core.worldobject`, `tools.worldmodel` and three documents and never
existed at all. The manifest filename `track.json` was a string literal at seven
sites. Nothing could be renamed and nothing could be generalized, because there
was no single place that said what a bundle *is*.

Both old names were also wrong in the same way: they welded the container to
**one asset kind**. A car bundle called `MUSCLE.criteriontrack` containing
`track.json` is a lie in two words. The container is the SDK's, so it takes the
SDK's own namespace — the same `src` that names `srcsdk`, SRC Explorer and the
`src://` URIs in `core.uri` — and the kind travels *inside* as data:

    asset.json  {"kind": "track", "name": "APTL", ...}

That is the correctness-by-construction version of the same decision. A second
asset kind costs a `kind` string, not a second container, a second manifest
name, a second reader and a second writer.

What every bundle carries
-------------------------
`REQUIRED` is the contract and `check()` enforces it. Four of the five fields
exist to stop a bundle being ambiguous about something a return path must know:

    kind            which `core.assetkind` this is. **Without it an importer
                    has to guess from the payload**, which is how a crash
                    junction's triggers and a race track's became
                    indistinguishable before the gameplay layer was recorded.
    name            the asset's own name, upper-cased as the game spells it
    source          the file it was projected from, so a diff can find it
    projected_from  the platform, because a GameCube track and a PS2 track
                    produce the same semantic objects from different bytes
    unavailable     **what is deliberately absent, and why.** A subsystem the
                    SDK cannot supply must be named; otherwise a track with
                    three missing subsystems is indistinguishable from a track
                    that has none, and a user cannot tell an empty asset from
                    an unread one.

Reading the old name
--------------------
`read()` accepts `.criteriontrack` directories and `track.json` manifests and
normalizes them, because bundles exported before 2026-08-03 are on somebody's
disk and breaking them would be a regression. It never *writes* the old names.
The shim is small, dated and in one place, which is the only kind of
compatibility layer worth having.

Stdlib-only apart from the SDK.
"""
import collections
import hashlib
import json
import os

from . import assetlog


#: The bundle directory's suffix, and the manifest inside it.
SUFFIX = ".srcasset"
MANIFEST = "asset.json"
#: The glTF payload, when the kind has geometry. Not every kind does.
GEOMETRY = "geometry.glb"
GEOMETRY_VIEW_SHA256 = "geometry_view_sha256"

#: Collision travels as **two** files, and the split is not arbitrary.
#:
#: `collision.glb` is the surface a person edits: triangles, and one material
#: slot per `ECollisionTag` so the surface kind is visible and changeable in
#: the tool. `collision.json` is everything a triangle mesh cannot express --
#: the BSP tree, the polygon flags and the fourth vertex float — carried
#: verbatim so a return path reproduces the unit exactly rather than rebuilding
#: a tree that is merely equivalent.
#:
#: Keeping the tree out of the mesh is deliberate: a rebuilt BSP is a different
#: tree, and a round trip that silently substitutes one stops being evidence.
COLLISION_GEOMETRY = "collision.glb"
COLLISION_DATA = "collision.json"

#: Every chevron slot's world-space vertices, and whether the slot is on.
#:
#: **The payload that made chevrons authorable.** A chevron reaches Blender
#: inside `GEOMETRY` — as `chevron[0] PRELITWORLD` and `chevron[1]
#: PRELITWORLD` -- and `GEOMETRY` reaches no writer, so a chevron was visible,
#: exportable and unwritable by every path: `blender.sceneread` contains no
#: chevron code at all and `codecs.psswrite` carries the `.pss` section as
#: `copied`. This is the record the return path reads, standing to a chevron
#: exactly as `COLLISION_DATA` stands to a collision sector.
#:
#: A slot is listed even when it is disabled, because `mabChevronExists` is
#: authored state — 20 of the corpus's 320 slots ship off — and omitting a
#: disabled slot would make that flag invisible to anything but a hex editor.
CHEVRON_DATA = "chevrons.json"

#: World geometry a user moved in Blender, and **only** that.
#:
#: Written by `blender.sceneread`, never by the exporter, and absent from every
#: bundle nobody has edited — which is what makes it a diff rather than a
#: second representation of the geometry `geometry.glb` already carries. Each
#: entry names one `.psw` mesh by `(unit, mesh)` and states three positions per
#: face, in face order, because face corners are the only vertex identity that
#: survives Blender's importer (`model.worldedit.vertices_from_corners`).
#:
#: The add-on states what it can see; the SDK owns the join and every byte.
WORLD_GEOMETRY_DATA = "world_geometry.json"

#: Native `.pss` render objects changed in Blender. A separate diff from the
#: streamed `.psw` geometry so each writer receives only its own file's rows.
RESIDENT_GEOMETRY_DATA = "resident_geometry.json"
ENVIRONMENT_EDITS = "environment_edits.json"

#: A Burnout 2 PS2 car's **reshaped render meshes**, a diff like
#: `WORLD_GEOMETRY_DATA` above and joined the same way. Written by
#: `blender.sceneread` only when a mesh of an `.rcx`/`.rcf` bundle moved, and
#: by nothing else. Each entry names one render object by `(kind, index)` and
#: states three positions per face, in face order; `tools.rcxreturn` joins
#: them through `codecs.rcx.car_mesh`'s triangle list and regenerates the
#: object's chain with `tools.vehiclegen` (added RC21).
VEHICLE_GEOMETRY_DATA = "vehicle_geometry.json"

#: A Generation 2/3 vehicle's **complete writable surface**, not a diff.
#:
#: Written by the exporter and rewritten by `blender.sceneread`, which is what
#: makes it the opposite of `WORLD_GEOMETRY_DATA` above: a world mesh's record
#: exists only when somebody moved one, because the `.psw`'s geometry is
#: already in `geometry.glb`. A `.bgv` has no such second copy. Its LOD table,
#: object chain, mesh fields, placement matrices and bounding boxes reach the
#: bundle **here or nowhere**, and `model.vehicleedit.record_of` measured the
#: alternative: of the 29 to 1,076 scalars `codecs.bgvwrite` packs, the
#: manifest carried two, both rounded to four decimal places.
#:
#: `model.vehicleedit` owns the shape and the field-by-field authoring
#: contract; this constant is only the name it travels under.
VEHICLE_DATA = "vehicle.json"

#: A Generation 2/3 vehicle's **deformation graph**: bones, their parents,
#: their rest transforms, and every join that hangs something off them.
#:
#: Separate from `VEHICLE_DATA` on purpose, and the split is the same one that
#: file already makes. `vehicle.json` is *the writable surface* — every scalar
#: `codecs.bgvwrite` packs, and nothing else, so `blender.sceneread` can
#: rewrite it and `model.vehicleedit.apply` can be strict about a missing
#: field. The rig is **read-only**: nothing in this SDK packs a bone matrix, a
#: skin weight or a tag point back, so putting them in the writable record
#: would make `apply` demand fields it can never write and would invite an
#: edit with no return path.
#:
#: It is also what makes the collision hull and the body one object rather than
#: two: the hull's `maVertWeightData` names the *same* nineteen bones the body
#: parts, the wheels and the tag points name, so a single armature here is what
#: turns four decoded arrays into one vehicle.
VEHICLE_RIG = "rig.json"
#: A Generation 2/3 vehicle's **coarser levels of detail**, one GLB per
#: populated level below the finest: `detail/lod<level>.glb`.
#:
#: Separate from `GEOMETRY` because the finest level owns every placement
#: identity — `maWheelMatrices` and `maBodyPartMatrices` belong to the *car*,
#: not to a level, so a second level tagging the same slots would put two
#: objects on one record and `sceneread` would refuse the export. These
#: payloads carry no identity at all: they are a thing to look at, and the
#: thing to edit is one collection away.
VEHICLE_DETAIL = "detail"

#: A Generation 2/3 vehicle's **wheel speed variants**, one GLB per surplus
#: `mapWheelObject` slot: `wheelspeed/slot<n>.glb`.
#:
#: `RenderVehicle` indexes that array by `|marWheelSpeeds[i]|` at 25 and 50, so
#: the surplus slots are the same wheel pre-blurred for motion — real geometry
#: the player sees, drawn at the same four transforms as the resting wheel.
#: Present and hidden, because standing them in `Body` would put three wheels
#: in each arch.
VEHICLE_WHEEL_SPEED = "wheelspeed"

#: A Generation 2/3 vehicle's **shadow proxies**: the flattened low-polygon
#: body and wheel the engine projects under the car.
#:
#: They hang off `CB4VehicleData` rather than off a LOD slot, which is why the
#: LOD walk never produced them. Which of the four object pointers holds them
#: is a **version** question, not a family one — see
#: `codecs.bgvmodel.SHADOW_SLOTS`.
VEHICLE_SHADOW = "shadow.glb"


#: Textures travel as **files, not as pixels inside the geometry**.
#:
#: `geometry.glb` has always embedded a texture as RGBA so a viewer could show
#: it. That is a *picture of the asset*: the palette and the index array — the
#: form the engine actually stores and the only form the SDK can write back --
#: are gone by the time they reach the GLB, so an edit made there could never
#: return to the game. Since 2026-08-04 the SDK can encode a PS2 raster, and
#: that made the embedding a place where information disappeared **because it
#: traveled through the package**, which is the one thing this container
#: exists to prevent.
#:
#: So a bundle carries `textures/<name>.png` as **indexed** PNGs wherever the
#: raster is palettised — the game's own palette in `PLTE`/`tRNS`, the game's
#: own indices, and the RenderWare scalars in `tEXt`. The GLB keeps its
#: embedded copies for display; those are derived, and the files are canonical.
#: `asset.json`'s `textures` block says, per texture, which of the two it is.
TEXTURES = "textures"

#: The manifest key describing what is in `textures/`. One entry per file:
#: `name` (the engine's), `file`, `width`, `height`, `depth`, `editable`, and
#: `reason` when it is not. **A folder of PNGs cannot say which of them can go
#: back into the game**, and a user who edits a view-only one deserves to be
#: told before they start rather than at import.
TEXTURE_INDEX = "textures"

#: The logical ownership model, projected out of `model.trackresource`: one
#: entry per resource this bundle carries, with the physical files that consume
#: it, its sharing policy and whether an edit fans out.
#:
#: **This is the manifest key the authoring layer is built on.** The add-on runs
#: outside the checkout and cannot import `model.trackresource`, so the
#: hierarchy Blender builds and the warnings a user reads are projected here and
#: read back rather than restated — the drift `label_for` already exists to
#: prevent, applied to ownership.
RESOURCES = "resources"
#: Resources this asset **names and does not own**, one entry per resource:
#: `name`, `owner`, `ownership` and why it is not here.
#:
#: A positive statement of ownership, and it replaces an `unavailable` entry
#: that said the opposite. A Generation 2/3 car's window and underside
#: registers select a raster by name out of the build's global dictionary; the
#: material arrives in Blender under that exact name and its identity **is**
#: the name, so the old entry — which rendered in the outliner as
#: `NotSupportedYet.shared textures` — accused the add-on of a gap it does
#: not have.
#:
#: **Not `TEXTURE_INDEX`.** That key is documented as one entry per *file* and
#: says whether each can go back into the game; a shared resource has no file
#: here by design, and a fileless row in a per-file index is the kind of
#: overload that makes a contract mean two things. `test_gen23vehicleexport`
#: caught exactly that on the first attempt, which is the index's own contract
#: defending itself.
SHARED_RESOURCES = "shared_resources"


#: Names written before 2026-08-03, read and never written.
#:
#: `.srctrack` is here despite never having been written by any code: it was
#: declared in `core.worldobject.bundle_contract`, printed by
#: `tools.worldmodel` and documented in `TRACK_AUTHORING_PLUGIN.md`, so a
#: reader following the documentation would have created one by hand.
LEGACY_SUFFIXES = (".criteriontrack", ".srctrack")
LEGACY_MANIFESTS = ("track.json",)

#: Fields every asset document must carry. See the module docstring for why
#: each one is load-bearing rather than merely useful.
REQUIRED = ("kind", "name", "source", "projected_from", "unavailable")

#: The build this asset was authored for, as `core.buildid.BuildRef.to_dict()`.
#:
#: **`projected_from` is a platform and a platform is not a build.** It answers
#: *"which bytes did this come from?"* — a GameCube track and a PS2 track
#: produce the same semantic objects — and that was the whole question while
#: every bundle came from one title. It cannot separate Burnout 2 retail NTSC-U
#: from Burnout 2 retail PAL, from a Burnout 2 prototype, or from Burnout 3:
#: all four are `"ps2"`.
#:
#: This is deliberately **not** in `REQUIRED`. Every bundle written before
#: 2026-08-14 lacks it, `write()` refuses an incomplete document, and making
#: the field mandatory would turn every existing bundle into an error at the
#: moment the SDK learned to read it. The enforcement point is the
#: *compatibility gate*, which refuses to rebuild without one — an operation
#: refusing is actionable, a container refusing to open is not.
#:
#: What is *not* allowed is silence: `write()` records the absence in
#: `unavailable` under this key, using the mechanism the container already has
#: for a subsystem that is deliberately missing. A bundle therefore either
#: names its build or states that it does not know it, and there is no third
#: case a reader has to guess about.
BUILD_IDENTITY = "build_identity"

#: Which exact file this bundle was projected from: a path and a digest.
#:
#: **`name` and `source` do not identify an asset, and the corpus says so with
#: a number.** Measured 2026-08-20 over a complete Burnout 2 retail NTSC-U PS2
#: track export: **60 bundles carry 30 distinct in-manifest identities** --
#: every one has exactly one twin it cannot be told apart from by anything
#: inside it. `name` is `APTL`, `source` is the basename `APTL.PSW`,
#: `projected_from` is `ps2` and `build_identity` is the same disc for both,
#: because what separates them is `TRACKS/FORWARD/` from `TRACKS/REVERSE/` --
#: and a directory is not in the file. A bundle moved out of the tree that
#: named it stops being traceable, which is the one thing an archival export
#: exists to prevent.
#:
#: So the path is stored **relative to the build root**, which is unique within
#: a build by construction, and the digest is of the entry point's bytes --
#: `sha256` answers *"is this still the file I exported?"* where a path only
#: answers *"where was it?"*. `within_build` is False when the source was
#: outside the corpus and `path` is then a bare filename: a reader must be able
#: to tell a build-relative path from a name, or the two are one ambiguous
#: string.
#:
#: Deliberately **not** in `REQUIRED`, and its absence is recorded rather than
#: silent — the same discipline, and for the same reason, as `BUILD_IDENTITY`
#: above. It names the **entry point** and not the closure: a track is built
#: from its companions too, and which companions is re-derivable from this
#: field plus `core.assetclosure`, where hashing them is a separate job with a
#: separate price.
SOURCE_REF = "source_ref"

#: Why a bundle may carry no `SOURCE_REF`. Read by a frontend, so it says what
#: a modder can do about it rather than naming a function.
NO_SOURCE_REF_WHY = ("the exporter did not state which file this was "
                     "projected from, so the bundle names its build but not "
                     "its place in it")

#: Which colour-decode convention produced the vertex colors in this bundle's
#: geometry, as `model.ps2mesh.COLOUR_DECODE_CONVENTION` (2026-12-12).
#:
#: **A bundle states the colors a user starts from, and the return path joins
#: the user's colors against a fresh decode.** The two agree only if they were
#: decoded under one rule. Until 2026-12-08 `ps2mesh` masked blue's low bit on
#: every color array; since then it reports the bit wherever the array is not
#: the ADC carrier (every Burnout 1 PS2 world array). A bundle without this key
#: was written before the key existed, and `tools.trackimport` then reads a
#: returned blue equal to the decoded blue with its low bit cleared, on such a
#: vertex, as unchanged (`model.worldedit.attribute_from_corners`). Not in
#: `REQUIRED`, for the reason `BUILD_IDENTITY` is not: every older bundle lacks
#: it, and its absence is the information.
COLOUR_DECODE = "colour_decode"

#: **Every constant the Blender addon must restate**, named here by the owner.
#:
#: `blender/bundle.py` is a copy across a real process boundary — the addon is
#: installed without `srcsdk` on the path — and the copy is pinned by
#: `test_sdkarchitecture.TheAddonAgreesWithTheContainerTests`. That test used to
#: hardcode its own list of names, which meant adding a payload here and
#: forgetting the addon **passed every test and failed at runtime**: adding
#: `COLLISION_GEOMETRY` produced `module 'bundle' has no attribute
#: 'COLLISION_GEOMETRY'` in the middle of a user's import, with 4,476 objects
#: already in the scene.
#:
#: Declaring the list beside the constants moves that from a runtime failure to
#: a build failure. A new payload is one entry here and one in the addon; miss
#: the second and the suite says so.
CONTAINER_FACTS = ("SUFFIX", "MANIFEST", "GEOMETRY", "COLLISION_GEOMETRY",
                   "COLLISION_DATA", "CHEVRON_DATA", "WORLD_GEOMETRY_DATA",
                   "RESIDENT_GEOMETRY_DATA", "ENVIRONMENT_EDITS",
                   "VEHICLE_GEOMETRY_DATA", "VEHICLE_DATA",
                   "VEHICLE_RIG", "VEHICLE_DETAIL", "VEHICLE_WHEEL_SPEED",
                   "VEHICLE_SHADOW", "TEXTURES", "TEXTURE_INDEX", "RESOURCES", "SHARED_RESOURCES",
                   "LEGACY_SUFFIXES", "LEGACY_MANIFESTS")


class BundleError(ValueError):
    """A bundle is not one, or does not carry what a bundle must."""


def directory_name(name, kind=""):
    """What to call the bundle directory for this asset.

    The kind is *not* in the name. It is in the manifest, where a reader can
    get it without parsing a filename — and where renaming the directory
    cannot make it wrong. `kind` is accepted so callers can pass it without
    thinking about it and so this docstring is where the decision is recorded.
    """
    return "%s%s" % (name, SUFFIX)


def path_for(parent, name, kind=""):
    return os.path.join(parent, directory_name(name, kind))


def source_ref(path):
    """`{path, within_build, sha256, bytes}` for `path`, or None if unreadable.

    The one owner of *how a bundle names the file it came from*. Seven
    projections spelled `os.path.basename(path)` into `doc["source"]` and all
    seven made the same lossy choice; this is what they should have had beside
    it.

    The path is relative to the **build root** and `/`-separated, so it is
    stable across machines, states the direction and layer a filename cannot
    (`TRACKS/REVERSE/APTL/APTL.PSW`), and is unique within a build because a
    filesystem makes it so. Outside the corpus there is no build root to be
    relative to, so the basename is stored and `within_build` says which of the
    two a reader is holding.

    A digest is cheap next to a projection — a 21 MB `.psw` hashes in about
    50 ms against seconds to export — and it is the half that survives a file
    being replaced under the same name. `""` when the bytes could not be read:
    a measurement that could not be taken is not a measurement of zero.
    """
    from ..core import title as _title
    if not path:
        return None
    host, sep, inner = str(path).partition("!")
    if sep and inner:
        return _image_source_ref(host, inner, path)
    try:
        full = os.path.abspath(path)
        size = os.path.getsize(full)
    except OSError:
        return None
    try:
        root = _title.build_root_of(full)
    except (RuntimeError, OSError):
        root = ""
    if root:
        rel = os.path.relpath(full, root).replace(os.sep, "/")
    else:
        rel = os.path.basename(full)
    out = collections.OrderedDict()
    out["path"] = rel
    out["within_build"] = bool(root)
    out["sha256"] = assetlog.digest_of(full)
    out["bytes"] = size
    return out


def _image_source_ref(host, inner, locator):
    """`source_ref` for a file inside a disc image: `image.iso!/A/B.RCX`.

    **The Explorer's ordinary way of opening a car** (RC21 Candidate 2, audit
    D3). `os.path.getsize` fails on a locator, so every bundle exported from
    the disc tree recorded `source_ref = None`, and the Burnout 2 car route —
    which fails closed without a digest, correctly — refused every edit of a
    car opened the way the Explorer opens one.

    The bytes are read through `core.openable`, the one reader of a locator.
    `path` is the path *inside the image*, which is the path a patch names and
    the path the build's folder would give; `within_build` is True for the
    same reason. The image is named by its **basename only**: a bundle is a
    thing people share, and an absolute path in it is a fact about one
    machine.
    """
    from ..core import openable
    import hashlib
    try:
        blob = openable.read_bytes(locator)
    except Exception:                                        # noqa: BLE001
        return None
    out = collections.OrderedDict()
    out["path"] = inner.replace("\\", "/").lstrip("/")
    out["within_build"] = True
    out["sha256"] = hashlib.sha256(blob).hexdigest()
    out["bytes"] = len(blob)
    out["container"] = collections.OrderedDict(
        [("kind", "disc-image"), ("name", os.path.basename(host))])
    return out


#: Container filenames every asset of a kind shares, so the filename names the
#: *format* and not the asset. A Generation 2/3 track is
#: `<track>/STREAMED.DAT`, so `os.path.splitext(basename)` gives `STREAMED` for
#: every track in the game and the Explorer exported `STREAMED.srcasset`,
#: `STREAMED (2).srcasset`, `STREAMED (3).srcasset`…
#:
#: **Listed, not pattern-matched.** "Looks generic" is a judgment; a name that
#: is literally the same for every asset is a fact, and a Generation 0/1 world
#: really is called `APTL.PSW` and must keep its own name.
GENERIC_CONTAINERS = frozenset((
    "STREAMED", "STATIC", "GAMEDATA", "ENVIRO", "PROPINST", "L1",
))

#: Characters a Windows filename may not contain, plus the separators.
_ILLEGAL = set('<>:"/\\|?*') | set(chr(c) for c in range(32))

#: Windows refuses these as filenames whatever the extension.
_RESERVED = frozenset(
    ["CON", "PRN", "AUX", "NUL"]
    + ["COM%d" % n for n in range(1, 10)]
    + ["LPT%d" % n for n in range(1, 10)])


def sanitise_name(name, fallback="asset"):
    """A bundle name safe to use as a directory name on any host.

    Deterministic: the same input always gives the same output, because a
    bundle path is compared against what is already on disc.
    """
    cleaned = "".join("_" if c in _ILLEGAL else c for c in (name or ""))
    # Windows silently strips trailing dots and spaces, which would make
    # `occupant()` test a different path from the one created.
    cleaned = cleaned.strip().rstrip(". ")
    if not cleaned:
        return fallback
    if cleaned.upper() in _RESERVED:
        return cleaned + "_"
    return cleaned


def asset_name_for(path, fallback="asset"):
    """What to call the bundle for the asset at `path`.

    **Presentation only.** This decides the name a *user* sees on a folder; the
    asset's identity is the manifest's `kind`, `name` and `source`, which the
    projections write and which this never touches.

    The rule: a filename that names the **format** rather than the asset is
    replaced by the immediate parent directory, which is where Criterion put
    the track's identity — `.../TRACKS/AS/K1_V1/STREAMED.DAT` is the track
    `K1_V1`. Any other filename is descriptive and is kept, so a Generation 0/1
    `APTL.PSW` still exports as `APTL`.

    One owner, because `tools.viewport` names the directory and
    `tools.trackexport` names the manifest, and the two disagreeing is the
    defect this replaces: the folder said `STREAMED` while the manifest inside
    it said `K1_V1`.
    """
    path = os.path.abspath(path)
    stem = os.path.splitext(os.path.basename(path))[0]
    if stem.upper() in GENERIC_CONTAINERS:
        parent = os.path.basename(os.path.dirname(path))
        if parent:
            stem = parent
    return sanitise_name(stem.upper(), fallback)


def manifest_path(bundle):
    """The manifest inside `bundle`, current name first. None if there is none."""
    for candidate in (MANIFEST,) + LEGACY_MANIFESTS:
        path = os.path.join(bundle, candidate)
        if os.path.isfile(path):
            return path
    return None


def geometry_path(bundle):
    path = os.path.join(bundle, GEOMETRY)
    return path if os.path.isfile(path) else None


def collision_path(bundle):
    """The collision mesh inside `bundle`, or None."""
    path = os.path.join(bundle, COLLISION_GEOMETRY)
    return path if os.path.isfile(path) else None


def collision_data_path(bundle):
    """The collision sidecar inside `bundle`, or None."""
    path = os.path.join(bundle, COLLISION_DATA)
    return path if os.path.isfile(path) else None


def textures_path(bundle):
    """The texture directory inside `bundle`, or None."""
    path = os.path.join(bundle, TEXTURES)
    return path if os.path.isdir(path) else None


def texture_files(bundle):
    """`{name: path}` for every texture in a bundle, keyed by the **engine's**
    name.

    Read from the manifest, never from the directory listing. A filename has
    been through `export.safe_name` and two engine names can flatten onto one,
    so the directory alone cannot answer *"which file is `APTL/Road_01`?"* --
    only the index that was written beside them can. A bundle with no index
    falls back to the stems, which is what a hand-made folder will have and is
    better than refusing to read one.
    """
    root = textures_path(bundle)
    if root is None:
        return {}
    try:
        doc = read(bundle)
    except BundleError:
        doc = {}
    out = {}
    for entry in doc.get(TEXTURE_INDEX) or ():
        path = os.path.join(root, entry.get("file", ""))
        if entry.get("name") and os.path.isfile(path):
            out[entry["name"]] = path
    if out:
        return out
    for name in sorted(os.listdir(root)):
        if name.lower().endswith(".png"):
            out[os.path.splitext(name)[0]] = os.path.join(root, name)
    return out


def is_bundle(path):
    """True when `path` is a directory the SDK can read as a bundle."""
    return os.path.isdir(path) and manifest_path(path) is not None


def looks_like_bundle_name(path):
    """True when the *name* claims to be a bundle, whatever is inside.

    Separate from `is_bundle` on purpose: a directory called `APTL.srcasset`
    with no manifest is a broken bundle and should be reported as one, not as
    an ordinary folder.
    """
    low = os.path.basename(os.path.normpath(path)).lower()
    return low.endswith((SUFFIX,) + LEGACY_SUFFIXES)


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------
def read(bundle):
    """The asset document inside `bundle`. Raises `BundleError` if there is none.

    A document written before the container was generalized has no `kind` and
    no `name`; both are recovered rather than rejected, because refusing to
    read a bundle somebody already made is a regression and the information is
    there under different keys.
    """
    path = manifest_path(bundle)
    if path is None:
        raise BundleError(
            "%s holds no %s -- it is not a bundle the SDK wrote"
            % (bundle, MANIFEST))
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as exc:
        raise BundleError("%s could not be read: %s" % (path, exc))
    return normalise(doc, bundle)


def normalise(doc, bundle=""):
    """Fill in what a pre-2026-08-03 document did not record.

    **Recovery, never invention.** `kind` becomes `"track"` only because the
    track was the only kind that had a bundle, which is a fact about the code
    rather than a guess about the file; `name` comes from the document's own
    `track` field or from the directory. Anything that cannot be recovered is
    left absent so `check()` reports it.
    """
    if not isinstance(doc, dict):
        raise BundleError("an asset document must be a JSON object")
    doc = dict(doc)
    if "kind" not in doc:
        # Every bundle in existence before the container was generalized was a
        # track: `tools.trackexport` was the only writer.
        doc["kind"] = "track"
    if "name" not in doc:
        name = doc.get("track") or ""
        if not name and bundle:
            base = os.path.basename(os.path.normpath(bundle))
            for suffix in (SUFFIX,) + LEGACY_SUFFIXES:
                if base.lower().endswith(suffix):
                    name = base[:-len(suffix)]
                    break
        if name:
            doc["name"] = name
    doc.setdefault("unavailable", {})
    # Derived, never stored as an independent fact: a bundle whose `label`
    # disagreed with its `kind` would be two answers to one question. It is
    # recomputed on every read and every write, so a kind renamed in
    # `core.assetkind` renames itself in every bundle ever written.
    doc["label"] = label_for(doc["kind"])
    return doc


def check(doc):
    """Field names a document is missing. Empty means it satisfies the contract."""
    return [f for f in REQUIRED if f not in doc]


# ---------------------------------------------------------------------------
# build identity
# ---------------------------------------------------------------------------
def identity_of(doc):
    """The `core.buildid.BuildRef` this bundle was authored for, or `None`.

    **`None` means nobody recorded one**, and it is never filled in from
    `projected_from`, the directory, the source filename or the codec. Every
    one of those was measured to be insufficient — a platform names four
    Burnout 2 builds and both Burnout 3 PS2 builds alike — so deriving an
    identity from them would manufacture exactly the false confidence this
    field exists to remove. A caller that needs one asks the gate, which
    refuses.
    """
    from ..core import buildid as _buildid
    if not isinstance(doc, dict):
        return None
    ref = _buildid.BuildRef.from_dict(doc.get(BUILD_IDENTITY))
    if ref is None or ref.empty:
        return None
    return ref


def with_identity(doc, ref):
    """A copy of `doc` carrying `ref`. Removes the field for `None`.

    Kept separate from `write()` so a transformation can carry identity
    forward without re-serializing a bundle — the identity has to survive
    import, edit and export, and a step that rebuilds the document is where it
    would otherwise be dropped.
    """
    doc = dict(doc or {})
    if ref is None or getattr(ref, "empty", True):
        doc.pop(BUILD_IDENTITY, None)
        return doc
    doc[BUILD_IDENTITY] = ref.to_dict()
    return doc


#: Why a bundle has no identity. One sentence, because it is shown to a user
#: who is about to be told an export cannot proceed.
NO_IDENTITY_WHY = (
    "nothing recorded which game build this asset was authored for. It cannot "
    "be inferred from the file, the platform or the directory: four Burnout 2 "
    "builds share one serial and every PS2 title projects from \"ps2\". "
    "Re-export from a source the SDK can identify, or state the build "
    "explicitly."
)


def kind_of(doc):
    return doc.get("kind") or ""


def label_for(kind):
    """What a *person* calls this kind. `core.assetkind` is the only owner.

    **The bundle carries its own vocabulary, as data.** The Blender addon is
    copied out of the checkout by `tools.blender_launch` and cannot import
    `srcsdk`, so anything it needs to *say* must either travel in the manifest
    or be restated in the addon — and a restated vocabulary is a second owner
    that will drift. `blender/bundle.py` restates the container *constants*
    because a filename cannot travel inside the file it names; a label has no
    such excuse.

    That is what left `bl_label = "Criterion Track"` on the sidebar panel of an
    addon whose menu entry already read "Burnout Asset", and the word "track"
    in the status line after importing a car.

    Falls back to the raw id rather than raising: a bundle written by a newer
    SDK and read by an older one should still name its kind, even clumsily.
    """
    try:
        from ..core import assetkind
    except Exception:                                       # noqa: BLE001
        return kind
    entry = assetkind.get(kind)
    return entry.label if entry is not None else kind


def occupant(path):
    """What a write to `path` would destroy, or None if nothing.

    **The bundle is where a user's Blender work lives.** `sceneread` writes
    edits back into the manifest, so re-exporting over a bundle that has been
    edited discards exactly the work the round trip exists to protect — and
    until now `write()` did that silently, because `os.makedirs` was the only
    thing that looked at the directory at all.

    Returns a dict a caller can put in front of a person: what kind and name
    is in there, when it was last written, and whether it carries geometry.
    Deliberately not a bool — "a folder exists" is not a warning anybody can
    act on, and *"APTL, a Track, saved 14:22 today"* is.
    """
    if not os.path.isdir(path):
        return None
    manifest = manifest_path(path)
    if manifest is None:
        # A directory that is in the way but is not ours. Still worth
        # reporting, and emphatically not something to overwrite quietly.
        return {"path": path, "bundle": False,
                "entries": len(os.listdir(path))}
    try:
        doc = read(path)
    except BundleError:
        doc = {}
    try:
        stamp = os.path.getmtime(manifest)
    except OSError:
        stamp = None
    return {"path": path, "bundle": True,
            "kind": doc.get("kind", ""),
            "label": doc.get("label", ""),
            "name": doc.get("name", ""),
            "geometry": geometry_path(path) is not None,
            "modified": stamp}


def payloads_of(bundle):
    """The payload names a bundle directory holds, sorted. `[]` if unreadable.

    **Here for the same reason `size_of` is here**, and it is the second time
    the rule has been earned: `layeraudit` caught the first version of the
    loss-ledger summary calling `os.listdir` inside `tools/viewport`. Which
    files a bundle contains is a fact about a bundle, and Layer 4 does not read
    storage.

    A directory entry is reported as a bare name and a payload written into a
    subdirectory — `textures/` is the only one — as the directory, because
    that is how `model.trackledger.PAYLOADS` and `write()`'s payload mapping
    both name it.
    """
    try:
        return sorted(os.listdir(bundle))
    except OSError:
        return []


def size_of(bundle):
    """Total bytes of everything in a bundle directory.

    Here rather than in the Explorer because **a bundle's size is a fact about
    a bundle**, and Layer 4 is forbidden from reading storage — `layeraudit`
    caught the first version of this walking `os.walk` inside `tools/viewport`
    and failed the build, which is the check working.

    Package export reported no size at all before this, so a 21 MB bundle and a
    nearly empty one produced identical dialogs.
    """
    total = 0
    for root, _dirs, files in os.walk(bundle):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def unused_path(parent, name, kind=""):
    """A bundle path beside `name` that nothing occupies. `NAME (2).srcasset`.

    The "keep both" answer. A user who says *do not overwrite* has told us
    they want the old one; inventing a name is the only way to honor that
    without making them type one.
    """
    candidate = path_for(parent, name, kind)
    if occupant(candidate) is None:
        return candidate
    for n in range(2, 1000):
        candidate = path_for(parent, "%s (%d)" % (name, n), kind)
        if occupant(candidate) is None:
            return candidate
    raise BundleError("no free bundle name beside %s" % name)


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------
def write(outdir, doc, glb=None, payloads=None, identity=None,
          source_file=None, log_sections=None, log_warnings=None,
          log_limitations=None, log_sdk_version="", log_source_hashes=None):
    """Write a bundle. Returns the document as stored.

    `payloads` is `{filename: bytes}` for anything beyond the manifest and the
    geometry — today `collision.glb` and `collision.json`. It is a mapping
    rather than a growing list of keyword arguments so a third payload costs a
    dict entry at the call site and nothing here.

    `identity` is the `core.buildid.BuildRef` this asset was authored for. It
    is optional and its **absence is recorded rather than ignored**: a bundle
    with no identity gets an `unavailable[BUILD_IDENTITY]` entry, so a reader
    can always tell *"nobody knew"* from *"nobody asked"*. Passing one here
    overrides whatever the document already carried, because the caller
    writing the bytes is the one that knows where they came from.

    `source_file` is the **absolute path of the file that was projected**, and
    it gets the same treatment: derived here through `source_ref` so every
    projection records provenance identically, and recorded as deliberately
    absent when a caller does not pass one. Together the two answer *which
    build* and *which file in it*, which is the whole of a bundle's identity --
    `kind`, `name` and `source` are a description, and 60 of this corpus's
    track bundles share theirs with a twin.

    **Refuses an incomplete document rather than writing one.** A bundle
    missing its `kind` reaches a frontend, renders, gets edited and fails at
    the return path — by which point the user has done the work. Failing here
    costs nothing.
    """
    missing = check(doc)
    if missing:
        raise BundleError(
            "an asset document must carry %s; this one is missing %s"
            % (", ".join(REQUIRED), ", ".join(missing)))
    if identity is not None:
        doc = with_identity(doc, identity)
    doc = dict(doc)
    if source_file is not None:
        ref = source_ref(source_file)
        if ref is not None:
            doc[SOURCE_REF] = ref
    if identity_of(doc) is None:
        # The container's own vocabulary for something deliberately absent.
        # Recording it here rather than at every call site means a new exporter
        # cannot produce an anonymous bundle by forgetting to say anything.
        unavail = dict(doc.get("unavailable") or {})
        # **`UNSUPPORTED`, because the state alone reads as an accusation.**
        # `UNAVAILABLE` renders as *could not be read*, and a viewport marker
        # saying that about a build identity tells a modder the SDK failed on
        # their file. It did not: `identity_of` refuses to derive one on
        # purpose, and `NO_IDENTITY_WHY` says so. The word is the reason.
        unavail.setdefault(BUILD_IDENTITY,
                           unavailable_entry(NO_IDENTITY_WHY, UNAVAILABLE,
                                             word="UNSUPPORTED"))
        doc["unavailable"] = unavail
    else:
        # An identity that arrived later supersedes a recorded absence; leaving
        # both would let a bundle say it knows and does not know at once.
        unavail = dict(doc.get("unavailable") or {})
        if unavail.pop(BUILD_IDENTITY, None) is not None:
            doc["unavailable"] = unavail
    # The same two cases for the source reference, and the same reason for
    # recording rather than omitting: a bundle either names the file it came
    # from or states that nobody asked, and there is no third case a reader has
    # to guess about.
    unavail = dict(doc.get("unavailable") or {})
    if doc.get(SOURCE_REF):
        if unavail.pop(SOURCE_REF, None) is not None:
            doc["unavailable"] = unavail
    else:
        unavail.setdefault(SOURCE_REF,
                           unavailable_entry(NO_SOURCE_REF_WHY, UNAVAILABLE,
                                             word="UNSUPPORTED"))
        doc["unavailable"] = unavail
    # The label travels with the document so a frontend that cannot import
    # `srcsdk` — the Blender addon is copied out of the checkout — can name
    # the kind without restating the vocabulary. Derived here, so it is never
    # a second source of truth. (`doc` is already a private copy by now.)
    doc["label"] = label_for(doc["kind"])
    # **The run id, so four logs become one story.** A golden-path run spans
    # the Explorer, Blender, the Explorer again and the patcher, and nothing
    # joined their records. `runid.stamp` never overwrites one a document
    # already carries — a bundle re-saved from Blender belongs to the run
    # that exported it, not to the one that edited it.
    from ..core import runid as _runid
    _runid.stamp(doc, "export bundle")
    if not os.path.isdir(outdir):
        os.makedirs(outdir)
    if glb is not None:
        with open(os.path.join(outdir, GEOMETRY), "wb") as fh:
            fh.write(glb)
        # The GLB is a view of the projected scene. Blender writes complete
        # corner records for edits; Apply does not read a hand-edited GLB.
        # Bind the view so a direct edit cannot produce a green empty Apply.
        doc[GEOMETRY_VIEW_SHA256] = hashlib.sha256(glb).hexdigest()
    for name, blob in (payloads or {}).items():
        if blob is None:
            continue
        # A payload name may contain a directory (`textures/road.png`), which
        # is what lets a *set* of files be a payload without this function
        # growing a second mechanism. The separator is normalized so a caller
        # composing keys with `os.path.join` on Windows still produces a
        # portable bundle — a `.srcasset` written here is read on other
        # machines, and `textures\road.png` is a filename there rather than a
        # path.
        rel = name.replace("\\", "/")
        target = os.path.join(outdir, *rel.split("/"))
        parent = os.path.dirname(target)
        if parent and not os.path.isdir(parent):
            os.makedirs(parent)
        with open(target, "wb") as fh:
            fh.write(blob)
    with open(os.path.join(outdir, MANIFEST), "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1)
    # **Every bundle carries its own explanation, whatever kind it is.**
    # This is the one place every asset kind already passes through, so
    # writing the companion report here means a new projection gets one by
    # existing rather than by remembering to ask — the same argument that put
    # the `unavailable[BUILD_IDENTITY]` default above rather than at each call
    # site. `log_sections` is how a kind contributes its own vocabulary;
    # `model.assetlog` never learns what those sections mean.
    #
    # A failure to render the report must not lose the bundle: the manifest
    # and the payloads are already on disc and they are the asset. The report
    # is a companion, and an exporter that raised here would destroy work over
    # a formatting bug.
    try:
        assetlog.write(outdir, doc, sections=log_sections or (),
                       warnings=log_warnings or (),
                       limitations=log_limitations or (),
                       sdk_version=log_sdk_version,
                       source_hashes=log_source_hashes)
    except Exception as exc:                                    # noqa: BLE001
        print("Burnout Asset: the companion report could not be written "
              "(%s: %s); the bundle itself is complete."
              % (type(exc).__name__, exc))
    return doc


#: Subsystems a person thinks in, and the manifest counts that answer them.
#:
#: Ordered as somebody reads a track: the shape of it, then what is painted on
#: it, then what is placed on it, then how it is filmed. A kind that has no
#: entry for a row simply does not show that row — a car has no lanes and
#: saying "0 lanes" about one is noise, not honesty.
SUBSYSTEMS = (
    ("geometry", ("meshes", "triangles")),
    ("materials", ("materials",)),
    ("textures", ("textures",)),
    ("lanes", ("lanes",)),
    ("nodes", ("nodes",)),
    ("triggers", ("trigger_groups",)),
    ("checkpoints", ("checkpoints",)),
    ("traffic lights", ("traffic_lights",)),
    ("hotspots", ("hotspots",)),
    # The traffic tail. A generator and a filler are each owned by exactly one
    # hull, so the three share a row: reporting them separately would print
    # three numbers where a reader wants "the traffic layout came through".
    # Corners are their own subsystem — they belong to the AI's racing line,
    # not to traffic.
    ("traffic layout", ("traffic_hulls", "traffic_generators",
                        "traffic_fillers")),
    ("corners", ("corners",)),
    # **Its own row, and not part of `geometry`.** A prop's shape rides in
    # `geometry.glb` with the rest of the resident world, and its *placements*
    # are the only thing in the static half a user can edit — so folding the
    # count into the mesh total would report the one writable subsystem in that
    # file as a fraction of an unwritable one. `COVERS` deliberately does not
    # list it under `gameplay` either: a track with no `.bgd` still has props.
    ("props", ("props",)),
    ("start grid", ("start_grid",)),
    ("replay cameras", ("replay_cameras",)),
    ("wheels", ("wheels",)),
    # **`parts` is Generation 0/1's key and `body_parts` is Generation 2/3's**,
    # and one row covers both because a reader asking "did the body parts come
    # through?" is asking one question. Listing only the first meant every
    # Generation 2/3 car's body parts were exported and reported by nobody.
    ("parts", ("parts", "body_parts")),
    # **A vehicle's collision is counted in vertices, a track's in sectors.**
    # Same subsystem, two shapes, and without these keys a car's convex hull
    # arrived in the bundle and in Blender while the success report said
    # nothing about it at all — the mirror of an unreported `unavailable`,
    # and just as misleading.
    ("collision", ("collision_sectors", "collision_polygons",
                   "collision_vertices", "collision_faces")),
    ("deformation rig", ("bones",)),
    ("tag points", ("tag_points",)),
    ("payloads", ("payloads",)),
)


#: An `unavailable` entry that explains several rows at once.
#:
#: Without this, a track whose `.bgd` was never found reported *"lanes: none in
#: this asset"* — which is a statement about the track and is false. The
#: gameplay data is missing because a file is missing, and every row it would
#: have filled must say so rather than each claiming an empty success.
COVERS = {
    "gameplay": ("lanes", "nodes", "triggers", "checkpoints",
                 "traffic lights", "hotspots", "start grid",
                 "traffic layout", "corners"),
    "geometry": ("materials", "textures"),
}


class State(object):
    """Why a subsystem is or is not in a bundle. **Four answers, not a bool.**

    A checkbox has two states and a user's question has four, so a list of
    empty boxes made *"this track has no crash gameplay"*, *"the SDK cannot
    decode GameCube world geometry"* and *"we chose not to export PS2 car
    normals"* look like the same failure. They are not remotely the same, and
    only one of them is anybody's problem.

        EXPORTED     it is in the bundle, and `detail` counts it
        EMPTY        this asset genuinely has none. Nothing is wrong
        OMITTED      the SDK read it and deliberately left it out, and says why
        UNAVAILABLE  the data is not there to read — a missing companion file
        UNSUPPORTED  the SDK does not implement this yet

    **Truthy only when exported**, so `if not present` keeps meaning "not in
    the bundle" for every caller written against the old boolean. That is the
    whole reason this is a class and not a string: a four-state answer that
    silently makes `if not state` false for *every* row would have turned a
    correct report into a wrong one at three call sites at once.
    """

    __slots__ = ("id", "heading", "reassuring")

    def __init__(self, id_, heading, reassuring):
        self.id = id_
        #: The group this row is printed under, in a person's words.
        self.heading = heading
        #: True when a row under this heading is never a problem.
        self.reassuring = reassuring

    def __bool__(self):
        return self.id == "exported"

    __nonzero__ = __bool__

    def __repr__(self):
        return "State(%s)" % self.id


EXPORTED = State("exported", "Included", True)
EMPTY = State("empty", "This asset does not have", True)
OMITTED = State("omitted", "Deliberately left out", True)
UNAVAILABLE = State("unavailable", "Could not be read", False)
UNSUPPORTED = State("unsupported", "Not supported yet", False)

#: Order the headings are shown in: what you got, then what was never there,
#: then our decisions, then the two that are actually gaps.
STATE_ORDER = (EXPORTED, EMPTY, OMITTED, UNAVAILABLE, UNSUPPORTED)

#: `unavailable` entries may be a plain string (every bundle written before
#: 2026-08-04) or `{"state": ..., "why": ...}`. A bare string means the SDK
#: could not supply it, which is what every such entry meant when the only
#: shape was a string — so old bundles keep reporting exactly as they did.
_STATES = {s.id: s for s in STATE_ORDER}


def unavailable_entry(why, state=UNAVAILABLE, word=""):
    """Build an `unavailable` value that carries its own state.

    `word` is the terminal classification a projector may attach — `ABSENT`,
    `UNAVAILABLE`, `DERIVED`, `UNINTERPRETED`, `UNSUPPORTED`. It exists
    because the five bundle **states** answer *"is it in this package?"* and a
    reader looking at a marker in a 3D viewport is asking the different
    question *"whose fault is this, and could it ever be here?"*.

    Those two questions gave the same four collection names to things as
    unlike as *the engine builds this at run time* and *the add-on has no
    representation for this*, and the second reading is the alarming one. A
    projector that knows which it means says so; one that does not, does not,
    and the state alone still renders exactly as before.

    `model.vehiclerep.ABSENCE_WORDS` is the vocabulary and its owner. This
    function deliberately does **not** validate against it — `model.bundle`
    is below `model.vehiclerep` and importing upward to check a string would
    invert the layering for no gain that a test cannot get.
    """
    entry = {"state": state.id, "why": why}
    if word:
        entry["word"] = word
    return entry


def _split(value):
    """`(state, why)` from either shape of an `unavailable` entry."""
    if isinstance(value, dict):
        return _STATES.get(value.get("state"), UNAVAILABLE), \
            str(value.get("why") or "")
    return UNAVAILABLE, str(value)


#: Count keys whose plural is not "add an s". `start_grid` is a single thing
#: with slots, so "4 start grid" was wrong in the other direction.
_PLURALS = {
    "start_grid": ("grid slot", "grid slots"),
    "collision_sectors": ("sector", "sectors"),
    "collision_polygons": ("polygon", "polygons"),
    "collision_vertices": ("vertex", "vertices"),
    "trigger_groups": ("trigger group", "trigger groups"),
    "traffic_lights": ("traffic light", "traffic lights"),
    "replay_cameras": ("replay camera", "replay cameras"),
    "materials": ("material", "materials"),
    "textures": ("texture", "textures"),
    "triangles": ("triangle", "triangles"),
    "meshes": ("mesh", "meshes"),
    "checkpoints": ("checkpoint", "checkpoints"),
    "hotspots": ("hotspot", "hotspots"),
    "wheels": ("wheel", "wheels"),
    "parts": ("part", "parts"),
    "lanes": ("lane", "lanes"),
    "nodes": ("node", "nodes"),
}


def _counted(n, key):
    """`"1 material"` / `"85 materials"`. **A report a person reads.**

    "1 materials" and "4 start grid" both shipped, from `"%d %s" % (n, key)`
    with the underscores swapped for spaces. A count is a sentence fragment,
    not a field name.
    """
    one, many = _PLURALS.get(key, (key.replace("_", " "),
                                   key.replace("_", " ")))
    return "%d %s" % (n, one if n == 1 else many)


def subsystems(doc):
    """`[(name, present, detail)]` — what came through and what did not.

    **The success report, and the one place it is computed.** Rendering this
    in the Explorer, in the CLI and in Blender from three separate readings of
    `counts` and `unavailable` is how three frontends come to disagree about
    the same bundle, so they all call this.

    `present` is a tri-state on purpose:

        True    the bundle carries it, and `detail` counts it
        False   the SDK could not supply it, and `detail` says **why**
        None    this kind has no such subsystem — not a gap, just absent

    Derived entirely from `counts` and `unavailable`; nothing new is stored,
    so a bundle written before this function existed reports correctly.
    """
    counts = doc.get("counts") or {}
    absent = doc.get("unavailable") or {}
    # A row whose owning subsystem is unavailable inherits that reason instead
    # of reporting an empty success of its own.
    covered = {}
    for owner, rows in COVERS.items():
        if owner in absent:
            for row in rows:
                covered.setdefault(row, owner)
    out = []
    for name, keys in SUBSYSTEMS:
        total = sum(counts.get(k, 0) or 0 for k in keys)
        if not total and name in covered:
            # **The reason is printed once, on the owner's row.** Repeating a
            # 140-character sentence on seven consecutive rows buries the one
            # line a reader needs under six copies of itself.
            owner = covered[name]
            state, _why = _split(absent[owner])
            out.append((name, state, "see %s" % owner))
        elif total:
            out.append((name, EXPORTED,
                        ", ".join(_counted(counts[k], k)
                                  for k in keys if counts.get(k))))
        elif name in absent:
            state, why = _split(absent[name])
            out.append((name, state, why))
        elif any(k in counts for k in keys):
            # **The projection ran and produced none.** That is a fact about
            # this asset, not a missing capability, and it is the difference
            # between "nothing is wrong" and "something is broken". It used to
            # report as present with the words "none in this asset", which put
            # a tick beside a subsystem the bundle does not contain.
            out.append((name, EMPTY, "this asset has none"))
    # Anything the exporter declared unavailable that has no counts row at all
    # -- `damage`, `handling`, `sound`, a per-file refusal. These are the rows
    # a user most needs, because nothing else in the bundle hints that they
    # were ever expected.
    named = {n for n, _k in SUBSYSTEMS}
    for key in sorted(absent):
        if key not in named:
            state, why = _split(absent[key])
            out.append((key, state, why))
    return out


def grouped(doc):
    """`[(State, [(name, detail)])]` — `subsystems` arranged for a reader.

    The dialog groups by *answer to the user's question* rather than listing
    thirteen rows in schema order, because "what did I get / what was never
    there / what is missing" is three questions and a flat list answers none of
    them. Headings with no rows are dropped.
    """
    buckets = {}
    for name, state, detail in subsystems(doc):
        buckets.setdefault(state.id, []).append((name, detail))
    return [(state, buckets[state.id])
            for state in STATE_ORDER if buckets.get(state.id)]


#: How wide the export report is allowed to be, and how much of that the
#: subsystem name may take. Both are here rather than in the Explorer because
#: **the dialog overflowed its window**: a 140-character reason printed on one
#: line pushed the box wider than the screen and the text was simply lost.
#: Wrapping is a property of the report, not of the window that shows it.
REPORT_WIDTH = 74
NAME_WIDTH = 17


def identity_lines(doc, width=REPORT_WIDTH):
    """The build this asset was authored for, as displayable lines.

    **States ignorance as loudly as knowledge.** A bundle with no identity gets
    a line saying so rather than no line at all: a missing heading reads as a
    question nobody asked, and this is exactly the field a user has to notice
    before an export refuses.
    """
    import textwrap

    ref = identity_of(doc)
    if ref is not None:
        return ["Authored for:", "  " + ref.describe(), ""]
    head = "  "
    body = textwrap.wrap(NO_IDENTITY_WHY, width=max(20, width - len(head)))
    return (["Authored for:", "  unknown build"]
            + [head + b for b in body] + [""])


def report_lines(doc, width=REPORT_WIDTH):
    """The export report as wrapped lines. **The one renderer.**

    Returns `[str]` with no line longer than `width`, grouped under headings a
    person can act on. The Explorer dialog, the CLI and the Blender sidebar all
    call this, so a fourth frontend cannot invent a fifth wording — which is
    the same reason `subsystems` exists.

    Rows are `name  detail`, with the detail wrapped under a hanging indent so
    a long explanation stays in its own column instead of running under the
    next subsystem's name.
    """
    import textwrap

    lines = []
    # The build this asset belongs to, first, because it changes what every
    # row below it means: the same subsystem list against the wrong build is a
    # different asset. One line here reaches the Explorer dialog, the CLI and
    # the Blender sidebar at once, which is the whole reason this is the one
    # renderer.
    for line in identity_lines(doc, width):
        lines.append(line)
    for state, rows in grouped(doc):
        if lines:
            lines.append("")
        lines.append("%s:" % state.heading)
        for name, detail in rows:
            head = "  %-*s " % (NAME_WIDTH, name)
            body = textwrap.wrap(detail or "", width=width - len(head)) or [""]
            lines.append((head + body[0]).rstrip())
            for extra in body[1:]:
                lines.append(" " * len(head) + extra)
    for line in sharing_lines(doc, width):
        lines.append(line)
    return lines


def sharing_lines(doc, width=REPORT_WIDTH):
    """What an edit to each resource will reach. `[]` where nothing is shared.

    **Rendered from the same block the exporter plans from.** A warning that
    said *"shared by 2 files"* while the writer touched one would be worse than
    no warning at all, so the sentence and the write plan read one dict --
    `RESOURCES`, projected out of `model.trackresource` at export.

    Only rows worth a sentence appear: a resource with one consumer that
    nothing else holds is the ordinary case, and a report that says so for
    every subsystem is one people stop reading.
    """
    import textwrap

    # **Precedence matters and the first version got it wrong.** It tested
    # `fans_out` first, so read-only world geometry printed *"editing it
    # changes all 2"* — a sentence about an edit nobody can make. Derived and
    # read-only are facts about what a writer can do and outrank sharing, which
    # is the same order `trackresource.sharing_note` uses.
    rows = []
    for entry in doc.get(RESOURCES) or ():
        n = len(entry.get("consumers") or ())
        label = entry.get("label") or entry.get("id")
        if entry.get("derived"):
            rows.append((label, "derived from the build; a writer must "
                                "regenerate it per build rather than copy it"))
        elif entry.get("read_only"):
            if n > 1:
                rows.append((label, "held by %d files and read-only, so "
                                    "nothing here can edit it" % n))
        elif entry.get("fans_out"):
            rows.append((label,
                         "shared by %d files -- editing it changes all %d: %s"
                         % (n, n, ", ".join(entry["consumers"]))))
        elif n > 1 and entry.get("scope") != "mode-specific":
            rows.append((label,
                         "%d files hold this and no proven key joins them, so "
                         "an edit cannot be fanned out" % n))
    if not rows:
        return []
    out = ["", "Sharing:"]
    for name, detail in rows:
        head = "  %-*s " % (NAME_WIDTH, name)
        body = textwrap.wrap(detail, width=width - len(head)) or [""]
        out.append((head + body[0]).rstrip())
        for extra in body[1:]:
            out.append(" " * len(head) + extra)
    return out


def describe(bundle):
    """One line naming what is in a bundle directory, for a UI or a log."""
    try:
        doc = read(bundle)
    except BundleError as exc:
        return str(exc)
    counts = doc.get("counts") or {}
    parts = ["%s %s" % (doc.get("label") or doc.get("kind", "?"),
                        doc.get("name", "?"))]
    if counts:
        parts.append(", ".join("%d %s" % (v, k)
                               for k, v in sorted(counts.items()) if v))
    absent = doc.get("unavailable") or {}
    if absent:
        parts.append("%d subsystem%s unavailable"
                     % (len(absent), "" if len(absent) == 1 else "s"))
    return "  |  ".join(parts)


# ---------------------------------------------------------------------------
# What Blender could not send back
# ---------------------------------------------------------------------------
#
# **An edit a user made and the SDK will not write is a fact the bundle
# carries and no surface read.** Measured live on 2026-08-27, on the exact
# path an alpha tester walked: Explorer exports `CAR1.BGV`, Blender imports it,
# the user raises the body shell 20 cm, Blender exports, Explorer applies. The
# add-on does its half correctly — `blender.sceneread.save` writes
# `unavailable["vehicle-geometry-writeback"]` naming the mesh and the reason.
# `tools.vehicleimport.plan` then diffs `vehicle.json` against the source
# `.bgv`, finds nothing (correctly: the record holds no vertices), and the
# Explorer says
#
#     Nothing to apply: this bundle matches CAR1.BGV exactly.
#     1212 fields was compared.
#
# which is **false**. The bundle does not match: it carries a refusal, in
# writing, that the dialog never opened. That is the one outcome this project's
# contract forbids outright — a silent success over a discarded edit — and it
# survived because the refusal and the reader lived in two different modules
# with nothing joining them.
#
# This is the join. The keys are the add-on's own; declaring them here rather
# than in the reader means a surface asks *"what did Blender refuse?"* instead
# of knowing which strings to look for, and a new refusal reaches every surface
# by being added once.

#: `unavailable` keys `blender.sceneread.save` writes when it **discards an
#: edit somebody made**. Ordered as a reader should meet them: the biggest
#: edit first. The label is what a person calls the thing they moved.
WRITEBACK_REFUSALS = (
    ("vehicle-geometry-writeback", "vehicle geometry"),
    ("vehicle-transform-writeback", "vehicle mesh placement"),
    ("vehicle-readonly-edits", "read-only markers"),
    ("vehicle-hull-writeback", "collision hull"),
    ("vehicle-material-writeback", "vehicle materials"),
    ("vehicle-placement-writeback", "wheel / body-part placement"),
    ("geometry-writeback", "world geometry"),
    ("resident-source", "resident scenery source"),
    ("logical-writeback", "gameplay lane curves"),
    ("logical-object-writeback", "imported scene objects"),
    ("object-creation-writeback", "copied objects"),
    ("placement-writeback", "resident placements"),
    ("collision-writeback", "collision"),
    ("texture-writeback", "textures"),
)

#: Keys the add-on writes that are **not** refusals: they say a payload in the
#: bundle is now behind its own diff record. Listing them here is what stops a
#: future reader treating "the GLB is the world as it was imported" as a lost
#: edit, which would be the same mistake in the opposite direction.
WRITEBACK_NOTES = ("geometry-view", "collision-geometry-view",
                   "vehicle-geometry-view")

#: The manifest key `blender.sceneread.save` stamps on every bundle it writes.
EDITED_IN = "edited_in"


def edited_in_blender(doc):
    """True when this bundle came back out of the add-on rather than the SDK.

    Read from the manifest's own stamp, so *"the user has been round the loop"*
    is a fact about the document and not a guess from the presence of a file.
    """
    return str((doc or {}).get(EDITED_IN) or "") == "blender"


def discarded_edits(doc):
    """`[(label, why)]` — every edit this bundle says was NOT written back.

    **The half of the round trip no surface was reading.** Empty for a bundle
    nobody edited, for a bundle whose every edit is applicable, and for one
    written before the add-on stamped these keys — so a caller may render it
    unconditionally and it stays silent when there is nothing to say.

    Order is `WRITEBACK_REFUSALS`', not the document's: a dict's key order is
    an artifact of which branch of `save()` ran first, and a user reading a
    list of what they lost should meet the largest loss at the top.
    """
    absent = (doc or {}).get("unavailable") or {}
    out = []
    for key, label in WRITEBACK_REFUSALS:
        if key not in absent:
            continue
        _state, why = _split(absent[key])
        out.append((label, why.strip()))
    return out


# ---------------------------------------------------------------------------
# A modder's folder is not a clean room
# ---------------------------------------------------------------------------
#
# **`payloads_of` answers *"what is in this directory?"* and three surfaces
# read it as *"what is in this bundle?"*.** They are the same list only for a
# folder nobody has touched. Measured 2026-08-27 on a bundle with the seven
# files an ordinary modder leaves beside their work — the original `CAR1.BGV`,
# a `.blend`, a README, some notes, a screenshot and three attempts at an OBJ
# -- the loss ledger's denominator went 29 to 37 and all eight extras were
# reported `UNKNOWN`, each with *"SRC has no entry describing this file …
# Please report it"*. Nothing was wrong: the manifest still named every
# payload, the plan was identical field for field, and the apply wrote the same
# bytes. The **report** was wrong, and it told a user their own notes were a
# defect in SRC.
#
# So a directory entry is classified before anything counts it. Three answers,
# and the middle one is the point:
#
#     payload     the bundle's own, named by the manifest or by a constant
#     companion   plainly the user's, and it cannot change how SRC reads this
#     unknown     neither — reported once, never per file, never as an error

#: Suffixes a modder's own file wears. Nothing here can be read as a payload:
#: no bundle constant names any of them, so a file with one of these suffixes
#: is either the user's or nothing.
COMPANION_SUFFIXES = (
    ".blend", ".blend1", ".blend2",          # the scene they are editing
    ".txt", ".md", ".rtf", ".log",           # notes
    # **A PNG at the bundle's root cannot be a texture**: the texture index
    # names files under `textures/`, so a loose image beside the manifest is a
    # screenshot somebody kept.
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp",
    ".zip", ".7z", ".rar",                   # a backup they made
    ".bak", ".old", ".orig", ".tmp",
    ".obj", ".mtl", ".fbx", ".dae", ".stl",  # geometry from another tool
    ".psd", ".xcf", ".kra",                  # texture sources
)

#: Names a modder's own file wears whatever its suffix.
COMPANION_NAMES = ("readme", "notes", "todo", "changelog", "license",
                   "credits", "desktop.ini", "thumbs.db", ".ds_store")


def _payload_names(doc):
    """Every entry name this manifest or the container vocabulary claims."""
    names = {MANIFEST.lower()}
    for attr in CONTAINER_FACTS:
        value = globals().get(attr)
        if isinstance(value, str) and value and not value.startswith("."):
            names.add(value.lower())
    for entry in (doc.get(TEXTURE_INDEX) or ()):
        if isinstance(entry, dict) and entry.get("file"):
            names.add(str(entry["file"]).split("/")[0].lower())
    for key in ("payloads", "files"):
        value = doc.get(key)
        if isinstance(value, (list, tuple)):
            for item in value:
                if isinstance(item, str):
                    names.add(item.split("/")[0].lower())
    return names



def _log_suffix():
    """`model.assetlog`'s suffix, lowered. Imported lazily: Layer 3 sibling."""
    try:
        from . import assetlog
        return str(assetlog.SUFFIX).lower()
    except Exception:                                        # noqa: BLE001
        return ".log"


def classify_entries(bundle, doc=None):
    """`(payloads, companions, unknown)` for a bundle directory.

    Names only, sorted, and the three lists partition the directory.

    **A companion is recognized by what it cannot be, not by what it is.** The
    source game file is a companion because the manifest's `source` names it;
    a `.blend` is one because no payload is ever a `.blend`. Anything the rule
    cannot place is `unknown` and is *reported once as a count*, because a file
    SRC does not read cannot change what SRC does — every payload is addressed
    by name out of the manifest and nothing here scans a directory for a
    candidate.
    """
    if doc is None:
        try:
            doc = read(bundle)
        except Exception:                                    # noqa: BLE001
            doc = {}
    claimed = _payload_names(doc)
    source = str(doc.get("source") or "").lower()
    stem = os.path.splitext(os.path.basename(
        os.path.normpath(bundle)))[0].lower()
    payloads, companions, unknown = [], [], []
    for name in payloads_of(bundle):
        low = name.lower()
        if low in claimed:
            payloads.append(name)
        elif low.endswith(_log_suffix()):
            # `model.assetlog` names its report after the asset, so no
            # constant can spell it — the same exception the two loss
            # ledgers' `payload_row` makes, for the same file.
            payloads.append(name)
        elif low == source:
            companions.append(name)
        elif low.endswith(COMPANION_SUFFIXES)                 or os.path.splitext(low)[0] in COMPANION_NAMES                 or low in COMPANION_NAMES:
            companions.append(name)
        else:
            unknown.append(name)
    return sorted(payloads), sorted(companions), sorted(unknown)


def extras_line(bundle, doc=None, limit=4):
    """One sentence naming what else is in the folder, or `""`.

    Deliberately one line and deliberately not a warning: *"do not nag for
    harmless clutter"*, and the count is what makes it checkable rather than
    reassuring.
    """
    _payloads, companions, unknown = classify_entries(bundle, doc)
    extras = companions + unknown
    if not extras:
        return ""
    shown = ", ".join(extras[:limit])
    if len(extras) > limit:
        shown += " and %d more" % (len(extras) - limit)
    return ("Also in this folder: %d file%s SRC does not read (%s). They are "
            "left alone." % (len(extras), "" if len(extras) == 1 else "s",
                             shown))
