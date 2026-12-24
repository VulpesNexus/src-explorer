"""
srcsdk.codecs.bgv — classic Burnout vehicle containers (BGV/BTV).

Current correlation sprint: 7,118 held files across PS2, Xbox, PSP, and
Xbox 360. Header semantics delegate to bgvmodel; native render adapters
separate PS2 DMA/VIF, Xbox vertex/index buffers, and PSP GE streams.
Xbox 360 native source streams decode XYZ, packed normals, UV0 and strip
topology, assembly and textures through bgvx360render; skinning remains unread.

Version is an identification clue, not a layout or authoring permission.
In particular 0x17 occurs on PS2, Xbox, and PSP with different native records.
The generic build route uses bgvwrite and remains PS2-only. The bounded Xbox
position/UV return route uses bgvxboxwrite and validates its source stamp.
PSP source-bound position/UV return uses bgvpspwrite; normal, rig, topology and
material changes are refused, and weighted-only legacy Blender return is held.
X360 source objects reach the 3D preview in unassembled local frames. Source-
bound UV0 return uses bgvx360write; all other native edits are refused. X360
zlib storage precedes big-endian metadata; generic rebuild remains refused.

The earlier 954-file, 134-file compression, and 1,145-file writer measurements
remain historical witnesses in GEN23_VEHICLE_MODEL.md and codec claims. The
current census and per-file operation scope are in the vehicle correlation
reports. Current authoring permissions always come from the relevant writer.

Stdlib-only.
"""
import struct
import zlib

from . import bgvmodel
from .base import Codec, register
from ..bin.binio import BinaryError, IncompleteFile
from ..core import outline, provenance
from ..core.outline import OutlineNode
from ..validate.framework import Checker
from ..core.counts import counted

#: zlib with default compression settings, which is what every compressed file
#: in the corpus uses. Checked as two bytes rather than one so that a file
#: beginning 0x78 for an unrelated reason is not mistaken for a stream.
ZLIB_MAGIC = b"\x78\xda"

#: Versions seen in the corpus, with what carries them. Used to *report*, never
#: to reject: an unrecognised version is a finding, and `validate()` warns
#: instead of refusing so that a new build still opens.
#: `{version: (titles, platforms, note)}`. **The structured form, and the one
#: to edit.** A game and a console are different kinds of fact and a reader
#: should not have to know which words in one string are which — the Metadata
#: pane said `Burnout 3, Dominator, Legends (PS2, PSP)` on one row and left a
#: user to sort three titles from two consoles (S18). Both string forms below
#: are derived from this, so they cannot drift from it or from each other.
VERSION_CARRIERS = {
    # **0x14 arrived with the corpus, not with a decode.** The 2026-07-29
    # reorganization brought a Burnout 3 NTSC-J demo the project had never
    # held, and 154 of its `.bgv` files carry version 0x14 — one rung
    # *below* the June 2004 prototype's 0x15, which is exactly where a
    # Japanese demo built earlier belongs. The assumption register caught it
    # on the first run against the new tree.
    0x14: (("Burnout 3: Takedown (demo)",), ("PlayStation 2",), ""),
    0x15: (("Burnout 3: Takedown",), ("PlayStation 2", "Xbox"), ""),
    0x17: (("Burnout 3: Takedown", "Burnout Dominator", "Burnout Legends"),
           ("PlayStation 2", "Xbox", "PSP"), ""),
    0x1D: (("Burnout Revenge",), ("PlayStation 2", "Xbox"), ""),
    0x1F: (("Burnout Revenge", "Burnout Dominator"), ("PlayStation 2", "Xbox"), ""),
    0x25: (("Burnout Revenge",), ("Xbox 360",),
           "big-endian and zlib-compressed"),
}


def carriers_of(version):
    """`(titles, platforms, note)` for a version, or `((), (), "")`."""
    return VERSION_CARRIERS.get(version, ((), (), ""))


#: The one-line form, derived. Kept because callers outside the Explorer read
#: it and a second hand-maintained table is how two answers come to disagree.
KNOWN_VERSIONS = {
    v: "%s (%s)%s" % (", ".join(titles), ", ".join(platforms),
                      (" -- " + note) if note else "")
    for v, (titles, platforms, note) in VERSION_CARRIERS.items()
}

#: The one version that is big-endian, and the one that is compressed. They are
#: the same version, and that is a measurement rather than a rule: nothing says
#: a future big-endian build must compress.
BIG_ENDIAN_VERSIONS = frozenset([0x25])
COMPRESSED_VERSIONS = frozenset([0x25])

#: A version word must be small. The corpus spans 0x15..0x25; the bound is
#: deliberately looser than that so a later title's version still identifies.
MAX_PLAUSIBLE_VERSION = 0x40

#: **This codec's own name for `mpaTagPoints`, and nothing more.** A codec
#: names the array a thing came out of and the taxonomy decides what that array
#: *is* -- the rule `semantics/explorer/classify.py` states as *"from the
#: array, and from nothing else"*, and the rule this SDK cannot break in the
#: other direction because `semantics` reads `srcsdk` and not the reverse. So
#: the word here is the member's, it is the same word `.tra` uses for the same
#: concept (`classify.TRA_EXTRAS["tags"]` -- "lights and effect anchors, named
#: exactly as a race car names its own"), and `classify.BGV_EXTRAS` is where it
#: is joined to a role. Spelling `effects` here instead would have put a
#: taxonomy category in a decoder, which is the shape of register row RC-V3.
TAG_ARRAY_ROLE = "tags"


# ---------------------------------------------------------------------------
# Capability
# ---------------------------------------------------------------------------
#: What each version reaches. **Every row stops at EXPORT and that is the
#: point**: `.bgv` has no writer, so nothing here may claim authoring however
#: well the payload decodes.
#:
#: The table exists now, before the writer, for the reason the traffic library
#: demonstrated the expensive way: a decoder that answers in the shared shape
#: is visible to every surface the day it lands, and one that does not is
#: reported as *"this format has nothing to show"* while it decodes half a
#: million triangles. Adding `T406`'s writer should be a `False -> True` in
#: this table and a `PROJECTIONS` entry, not another Explorer sprint.
BGV_TITLE = {
    0x14: ("Burnout 3", "PS2"), 0x15: ("Burnout 3", "PS2/Xbox"),
    0x17: ("Burnout 3 / Dominator / Legends", "PS2/PSP"),
    0x1D: ("Burnout Revenge", "PS2"), 0x1F: ("Revenge / Dominator", "PS2"),
    0x25: ("Burnout Revenge", "Xbox 360"),
}

#: The one runtime observation this codec holds -- T409 / RC-T7, 2026-09-11:
#: a version 0x17 PS2 payload the writer had emitted, loaded and drawn by
#: Burnout 3 under PCSX2. `capability()` reaches RUNTIME only inside this
#: population; an observation of one version on one platform says nothing
#: about another, and nothing about a file no writer can emit.
RUNTIME_OBSERVED_VERSION = 0x17
RUNTIME_OBSERVED_PLATFORM = "ps2"
RUNTIME_OBSERVATION = (
    "a .bgv written through this SDK's integrated texture route was loaded "
    "and drawn by Burnout 3 under PCSX2 on 2026-09-11: "
    "COMPACT TYPE 1's wheel discs and lower-body band render "
    "the palette entry the SDK wrote, against a retail control at the same "
    "screen. One vehicle, one title, one emulator -- an observation, not a "
    "guarantee that every written .bgv loads")


def _no_runtime_why(obj, model, exports):
    """Why RUNTIME is false for *this* file, in the order the answer decides.

    A file the writer refuses has no written file to have been loaded, and
    that is said first because it is the reason for 3,805 of 7,039 corpus
    vehicles (measured 2026-09-12); a version or a platform the observation
    did not cover is said as exactly that, never as a refusal.
    """
    if not exports:
        return ("no observation: this SDK writes nothing from this file, so "
                "nothing written from it exists to have been loaded")
    if obj.version != RUNTIME_OBSERVED_VERSION:
        return ("no observation for version 0x%02X: the one .bgv the game "
                "has loaded (on 2026-09-11) was version 0x%02X on PS2, "
                "and an observation of one version says nothing about "
                "another" % (obj.version, RUNTIME_OBSERVED_VERSION))
    return ("no observation for %s payload: the one .bgv the game has "
            "loaded (on 2026-09-11) was PS2"
            % bgvmodel.platform_phrase(bgvmodel.payload_platform(model)
                                       .platform))


#: Why a version does not export. One sentence, one owner — restating it per
#: row is how five copies of a fact come to disagree.
BGV_NO_WRITER = (
    "no writer emits this file: `codecs.bgvwrite` writes the versions whose "
    "whole corpus decodes and re-emits byte for byte, and admits each one only "
    "on that evidence -- widening it is a measurement, not an edit. Ask "
    "`bgvwrite.writable()` for this file's own reason; it names what would "
    "have to change")

#: Why nothing edits, on **every** version including the one that exports.
#: Identity is not authoring: carrying every byte passes an identity test, and
#: what proves a writer is edit locality — a semantic change that survives a
#: re-parse and touches only its own record. That is T407.
BGV_NO_MUTATION = (
    "this version re-emits byte for byte, and no field is offered for "
    "editing yet: identity proves the *reader*, and what proves a writer is "
    "a change that survives a re-parse and touches only its own record")


#: The renderer-register vocabulary, **owned by `codecs.bgvmodel`** and
#: re-exported here by assignment, not by copy. It moved when `model_scene`
#: needed it to name a mesh's material: `bgv` imports `bgvmodel`, so the model
#: layer cannot import back, and a second copy of a *name* is how a binding
#: stops matching without anything failing. Read the working there;
#: `bgv.TEXTURE_SLOTS` and `bgv.VTI_NUM` still resolve to the one definition.
TEXTURE_SLOTS = bgvmodel.TEXTURE_SLOTS
VTI_NUM = bgvmodel.VTI_NUM

#: Where slots 1..4 come from. One file, one name each, and the names are in the
#: executable's `.rodata` and in the dictionary itself — and in **no** `.bgv`:
#: a search of all 841 files of the Revenge 2005-07-14 prototype found them in
#: exactly two places, `Assets/DATA/GLOBAL.TXD` and `SLUS_212.42`.
GLOBAL_TEXTURE_DICTIONARY = "Data/Global.txd"

#: A 256-entry CLUT is 1,024 bytes, which is four GS blocks of 256 — so the
#: `u16` table in `CGtTexture.mTextureExt` counts **CBP units** and one palette
#: is 4 of them. `SetTexture` adds `value << 5` to the TEX0 high word, which
#: lands on `CBP`; the corpus states the same thing independently, because
#: every value in every table over 413 files is a multiple of 4.
CBP_UNIT_BYTES = 256

#: `mTextureExt` is at +144 of a `CGtTexture`; the palette table is at its start
#: and the count is one byte at +16 into it. Read out of
#: `SetTexture__18CB4VehicleRendererP10CGtTexturei` @0x1380F8 (Revenge
#: 2005-07-14), not guessed.
TEXTURE_EXT = 144
PALETTE_COUNT = TEXTURE_EXT + 16
MAX_PALETTES = 8


def vehicle_texture(model):
    """The vehicle's own `CGtTexture`, or None when it does not state one.

    **The class is `model.gen2track.Texture` and that is deliberate.** A
    `CGtTexture` is an engine structure, not a track structure, and its
    `cpPixels`/`palette`-relative-to-the-record rule was settled on 11,245
    track rasters. Writing a second reader here would be a second owner for one
    fact; what a vehicle adds is the *palette table*, which tracks do not have.

    Returns None on Xbox and Xbox 360, and that is a fact about the platform:
    those builds store DXT behind their own header instead of an indexed
    `RwRaster`. Measured — a plausible raster header at `mpTexture` on
    **1,922 of 2,615** files, and the split is exactly PS2+PSP against
    Xbox+X360.
    """
    from ..model import gen2track
    off = model.object_pointers[0] if model.object_pointers else 0
    if not off or off + 200 > len(model.payload):
        return None
    try:
        tex = gen2track.Texture(0, off, model.payload, be=model.big_endian)
    except Exception:                                       # noqa: BLE001
        return None
    if not (0 < tex.width <= 4096 and 0 < tex.height <= 4096
            and tex.depth in (4, 8, 16, 32)):
        return None
    return tex


def vehicle_native_raster(model):
    """`(Raster, palette count)` for an Xbox vehicle's paint record, or None.

    Header-only — what `capability` asks; `vehicle_native_paint` decodes.
    """
    if model is None or getattr(model, "big_endian", False):
        return None
    off = model.object_pointers[0] if model.object_pointers else 0
    if not off:
        return None
    from ..model import gen23raster
    p = model.payload
    if gen23raster.family(p, off, False) != gen23raster.XBOX:
        return None
    try:
        raster = gen23raster.xbox_raster(p, off)
    except gen23raster.RasterRefused:
        return None
    if raster.size_hint == gen23raster.XBOX_P8:
        count = len(gen23raster.xbox_palettes(p, off))
        return (raster, count) if count else None
    if raster.size_hint not in gen23raster.XBOX_FORMATS:
        return None
    return raster, 1


def vehicle_native_paint(model):
    """`(Raster, [(label, rgba)])` for an Xbox vehicle's own paint, or None.

    **The Xbox half of the gap `vehicle_texture` states.** That function
    returns None on Xbox by contract — every vehicle module downstream of it
    reads PS2 or PSP `RwRaster` fields — so the Xbox record is read here
    instead, by `model.gen23raster`, and nothing that relies on the contract
    changes. At `mpTexture` an Xbox vehicle stores the NV2A D3D texture
    resource (`0x00040001` at +0) in format `D3DFMT_P8`: one Morton-swizzled
    index plane and up to eight palettes listed from +0x14, one per paint
    scheme, exactly the shape the PS2 vehicle's eight CLUTs have. Measured
    2026-10-23 on the first 30 vehicles of each Xbox title (Burnout 3 v0x15 and
    v0x17, Revenge v0x1D): 60 of 60 are this record and decode; population in
    `tests.test_gen2platforms`.

    Xbox 360 (v0x25) states no `mpTexture` this reader can follow
    (`object_pointers[0]` is 0 on every file sampled) and answers None.
    """
    got = vehicle_native_raster(model)
    if got is None:
        return None
    raster, _count = got
    from ..model import gen23raster
    p, off = model.payload, raster.offset
    try:
        if raster.size_hint == gen23raster.XBOX_P8:
            pals = gen23raster.xbox_palettes(p, off)
            out = []
            for i in range(len(pals)):
                rgba = gen23raster.xbox_p8_rgba(p, off, i)[0]
                out.append((paint_label(i, len(pals)), rgba))
            return (raster, out) if out else None
        rgba = gen23raster.xbox_rgba(p, off)[0]
        return raster, [("paint", rgba)]
    except gen23raster.RasterRefused:
        return None


#: Held vehicle CLUTs usually store alpha in0..0x80. This is a conservative
#: palette/platform-discovery heuristic, not a GS hardware limit: stored
#: alpha129..255 is valid native data and remains distinct for GS arithmetic.
#: The independent DMA/platform evidence must establish a native draw path.
GS_MAX_ALPHA = 0x80


def paint_label(index, count):
    """The label the raster decoded through palette `index` carries.

    **Color 0 is the material's name, and that is a measurement rather than a
    convention.** `vehicle_palettes` returns CBP displacements and entry 0 is
    **0** on every file measured — it *is* the CLUT the raster's own `palette`
    pointer names, which is what the texture states about itself before any
    parameter selects a color. So the paint's own name binds to the paint's
    own palette, and the alternatives are named beside it.

    They are named, not dropped: a car ships up to eight colors and which one
    an instance wears is `CB4VehicleEssentialParams.mn8ColourPalette`, **which
    is not in this file**. Publishing only color 0 would make the other seven
    disappear by traveling through a package; publishing all eight under one
    name would give a material eight images and let the last one win.

    **No punctuation, because a label is also a filename.** `export.safe_name`
    keeps spaces and substitutes everything else, so `"paint, colour 1"` became
    `paint_ colour 1.png` in the bundle — an underscore and a space where a
    comma was. Widening the sanitizer would rename every other kind's textures
    for a cosmetic reason; choosing a label that survives it costs nothing and
    reads the same in the Materials pane.
    """
    return "paint" if index == 0 or count == 1 else "paint colour %d" % index


def paint_title(index, count=1):
    """What a person reads for the same bank: the colors counted from one, as
    the game's own car select steps through them. Nothing in any build names
    them."""
    return "Color %d" % (index + 1) if count > 1 else "paint"


def _bank_tracks(model, offset, count, note):
    """The paint of an Xbox or PSP vehicle: a track per color, with its levels.

    `note` takes the color's number as often as it has a `%d`.
    """
    from ..model import gen23raster
    tracks = gen23raster.tracks(model.payload, offset, False, None, "paint")
    for i, track in enumerate(tracks):
        track.label = track.key = paint_label(i, count)
        track.title = paint_title(i, count)
        track.material, track.paint = "paint", i
        if track.viewable:
            track.note = note % ((i,) * note.count("%d"))
    return tracks[:count]


def paint_is_ps2(model, tex):
    """Do the CLUT bytes behave like a PS2 CLUT?

    **Ask the file, not the platform** — and the answer is not the same as
    *"the raster header reads"*. Every Legends and Dominator PSP `.bgv` states
    a plausible `RwRaster` at `mpTexture` and its palette is **not** a PS2 one:
    sampled over 84 PSP files, every single one has CLUT entries with an alpha
    byte above 0x80, against **zero** across 204 PS2 files of five versions.
    The second oracle agrees and is not a near miss — mean adjacent-pixel
    difference reads **8.19 to 38.96, median 22.33** on PSP against **3.09 to
    17.76** on PS2, which is the difference between a painted texture and
    noise.

    So a PSP raster decoded through this path would produce a picture, and the
    picture would be wrong. **Decoding is not license to draw.** The header is
    still read and the resource is still `LOCAL` — the paint *is* in the file
    -- because identity and representation are different claims (T425).
    """
    if tex is None or tex.depth not in (4, 8):
        return False
    entries = 256 if tex.depth == 8 else 16
    at = tex.offset + tex.palette
    p = model.payload
    if at + 4 * entries > len(p):
        return False
    return all(p[at + 4 * i + 3] <= GS_MAX_ALPHA for i in range(entries))


def _psp_skin(model):
    """`model.pspvehicleskin`'s reading of a PSP car's raster, or None.

    Asked only for a PSP GE payload, so every PS2 branch below is untouched.
    """
    if model is None or getattr(model, "render_encoding", None) != "psp-ge":
        return None
    from ..model import pspvehicleskin
    return pspvehicleskin.skin_or_none(model)


def vehicle_palettes(model):
    """The color palettes this vehicle carries, as byte displacements.

    `CB4VehicleEssentialParams.mn8ColourPalette` indexes this table and
    `SetTexture` turns the entry into a `CBP` displacement. Measured over the
    413 files of v0x1F: 291 carry eight palettes, 92 carry one, and every value
    in every table is a multiple of 4. The order is authored, not arithmetic --
    `(0, 4, 16, 20, 8, 12, 24, 28)` — which is why this reads the table rather
    than generating it.

    Returns `[0]` when no table is readable, never an empty list: a texture
    always has the palette its own `palette` pointer names.
    """
    tex = vehicle_texture(model)
    if tex is None:
        return [0]
    p = model.payload
    at = tex.offset + PALETTE_COUNT
    if at >= len(p):
        return [0]
    count = p[at]
    if not 1 <= count <= MAX_PALETTES:
        return [0]
    e = ">" if model.big_endian else "<"
    if tex.offset + TEXTURE_EXT + 2 * count > len(p):
        return [0]
    values = struct.unpack_from(e + "%dH" % count, p, tex.offset + TEXTURE_EXT)
    return [v * CBP_UNIT_BYTES for v in values]


def vehicle_clut_layout(model):
    """`(buffer_width, [origin])` — where this vehicle's palettes really are.

    **`vehicle_palettes` describes the engine and this describes the file, and
    for a car with eight colors they are not the same arithmetic.** The table
    at `+144` holds GS *block numbers*; the engine turns one into a `CBP`
    displacement and moves the register, which is what `vehicle_palettes`
    returns. The bytes in the file are a plain row-major image of the CLUT
    buffer, and that buffer is **64 entries wide** on a car that carries eight
    palettes — so palette 4 begins 4,096 bytes in and palette 1 begins **64**,
    not 1,024, and every palette's row `r` steps 64 entries rather than 16.

    Reading them at the CBP displacement with a 16-wide stride is the same
    defect `PS2_FRONTEND_CLUT_LAYOUT.md` found in the front-end icons, in the
    other half of the corpus: **57 of the 67 retail Burnout 3 cars** declare
    `count=8 64x32 blocks=(0,4,16,20,8,12,24,28)` and decoded through the flat
    reading their paint comes out gray and speckled instead of the color the
    car is. `HSPCCAR20` is the demonstration — flat it is a gray texture, and
    read here it is the dark red its own retail icon shows.

    Falls back to `(16, [(0, 0)])` for the 10 cars that declare one palette and
    for anything that does not declare a shape, which is the reading those
    files always had.
    """
    from . import txd as txd_mod
    tex = vehicle_texture(model)
    if tex is None:
        return 16, [(0, 0)]
    try:
        raster = txd_mod.ps2_raster(model.payload, tex.offset)
    except txd_mod.RasterRefused:
        return 16, [(0, 0)]
    return txd_mod.ps2_clut_layout(raster)


def vehicle_paint_rgba(model, index=0, *, native_alpha=False):
    """The vehicle's texture decoded through paint color `index`, or None.

    One code path for every color, and the color is a *position in the CLUT
    buffer* rather than a displacement — see `vehicle_clut_layout`.
    Explicit native_alpha=True preserves GS alpha, including129..255, using
    that same strided palette layout. It is available only for the positively
    identified PS2 DMA model; the display projection remains the default.
    """
    from ..model import pixels as px
    if type(native_alpha) is not bool:
        raise TypeError("native_alpha must be a bool")
    if native_alpha and getattr(model,"render_encoding",None)!="ps2-dma":
        return None
    tex = vehicle_texture(model)
    if tex is None or not tex.indexed or not (tex.width and tex.height):
        return None
    width, origins = vehicle_clut_layout(model)
    if not 0 <= index < len(origins):
        return None
    blob = model.payload
    po = tex.offset + tex.pixels
    ao = tex.offset + tex.palette
    entries = 256 if tex.depth == 8 else 16
    if ao + 4 * entries > len(blob):
        return None
    try:
        idx = px.ps2_indices(blob, po, tex.width, tex.height, tex.depth)
    except ValueError:
        return None
    pal = px.clut_rgba(blob, ao, entries, width, origins[index],
                       native_alpha=native_alpha)
    return px.indexed_to_rgba(idx, pal, tex.width, tex.height)


def vehicle_markers(model):
    """This vehicle's `mpaTagPoints` as a `core.preview.MarkersTrack`, or None.

    **Both families**, because `bgvmodel.tag_points` reads both and a preview
    kind that answered for one of them would be a viewer telling a Burnout 3
    owner that his car has no headlights (`GEN2_TAG_POINTS` states where the
    second pair lives and what agrees with it). None where the model states no
    tags at all -- a codec may not publish an empty channel, because a surface
    would then draw an *enabled and empty* marker layer for a file that has
    none.

    **The positions are the car's own space at rest, and the track says so.**
    They are read file-relative, the reading `TAG_POINTER_BASE` settles
    against the two record-relative ones by two orders of magnitude, and every
    tag is skinned to two of the main bones exactly as the geometry is
    (`TAG_BONES`). So this is where a headlight sits on the undamaged car and
    not where it sits once a pose is applied, and a viewer that showed these
    over a deformed car would be drawing a claim the file does not make.

    **`mBBox` is not a bound on them, and this docstring says so because the
    tempting sentence is wrong.** Measured 2026-09-06 through this codec over
    two whole retail populations: Burnout 3 NTSC-U `PVEH`, 107 files, 2,364 of
    2,399 tags inside their own car's box and **35 outside**; Revenge NTSC-U
    `PVEH/HIGH`, 31 files, 700 of 749 inside and **49 outside**, 37 of those
    `StrobePoints` sitting at x = 1.5 on cars 0.99 m half-wide.
    `TAG_POINTER_BASE` reads *"12,152 tags decode, all inside mBBox"*, which
    is what separates the three pointer readings and is not reproducible as a
    containment rule on these two populations with `carbuild.OFF_BBOX_SUP`'s
    box; which population and which box it was taken over is NOT MEASURED
    here. So a consumer may frame on these points and may not clip by them.

    **Who reads each kind travels with the points**, from
    `model.vehicletagauthor.tag_consumers`, which is where the two searches
    and their two blind spots are written down. A marker layer that drew all
    eighteen kinds alike would present a kind with no located reader as live,
    and that is the whole reason this is on the track rather than in a shell.
    """
    from ..core import preview as preview_mod
    from ..model import vehicletagauthor as tagauthor
    tags = bgvmodel.tag_points(model)
    if not tags:
        return None
    consumers = tagauthor.tag_consumers()
    markers = []
    for tag in tags:
        name = tag.kind_name
        _status, said = consumers.get(name, ("", ""))
        markers.append(preview_mod.Marker(
            label=tag.label, position=tag.position, normal=tag.normal,
            kind=name, role=TAG_ARRAY_ROLE, grade=provenance.OBS, note=said))
    return preview_mod.MarkersTrack(
        label="tag points (mpaTagPoints)", markers=markers,
        role=TAG_ARRAY_ROLE, grade=provenance.OBS,
        consumers={k: v for k, v in consumers.items()
                   if any(m.kind == k for m in markers)},
        note="positions at rest -- every tag is skinned to two of the main "
             "bones exactly as the geometry is, so these are the anchors of "
             "the undamaged car and not of a posed one",
        obj=model)


def render_resources(obj):
    """Every texture drawing this vehicle can make the engine sample.

    Answers in `model.renderresource`'s shape. **This is not the file's texture
    list**, and the difference is the point: a `.bgv` contains one texture and
    drawing it samples five. A surface that enumerates the file and calls the
    result "this vehicle's textures" tells a modder the windows are theirs.
    """
    from ..model import renderresource as rr

    codec = VehicleContainerCodec()
    model = codec.model_of(obj)
    name = "0x%02X" % obj.version
    out, notes = [], []
    if model is None:
        return rr.Provenance(name, [rr.Resource(
            "paint", "body", rr.UNKNOWN,
            "the payload does not decode as CB4VehicleData, so nothing here "
            "has been traced")])

    psp_skin = _psp_skin(model)
    if psp_skin is not None:
        return rr.Provenance(name, [rr.Resource(
            "paint", "body, body parts and wheels", rr.LOCAL,
            evidence="CB4VehicleData.mpTexture resolves to a CGtTexture inside "
                     "this payload; %s, %s, %s, read by "
                     "the PSP raster bind (GE swizzled, 8888 CLUT)"
                     % (psp_skin.shape, counted(len(psp_skin.levels), "level"),
                        counted(psp_skin.palette_count, "palette")),
            source="this file",
            mechanism="mu8TextureIndex == 0 -> the vehicle's own raster; "
                      "+0xB1 selects the palette (CBP = palette + 4 x entries "
                      "x selection)",
            consumers=1, editable=psp_skin.writable,
            detail=("pixels and every palette writable through "
                    "model.pspvehicleskin" if psp_skin.writable
                    else psp_skin.why)),
            rr.Resource(
            "native vehicle appearance", "decoded meshes", rr.UNKNOWN,
            "Other material/register values are carried; global glass and "
            "underside ownership and shader linkage are not established on PSP.",
            editable=False, detail="The vehicle's own paint raster is the "
                                   "only texture this adapter decodes.")])
    # **Xbox, since 2026-10-23: the paint is this file's, and `previews` already
    # says so by decoding it.** Until then this function answered every non-PS2,
    # non-PSP car with the one UNKNOWN row below, which was true while nothing
    # read an Xbox `mpTexture`. `vehicle_native_paint` now does (P5a), so
    # `previews` offers the car's own palettes and the bundle ships them -- and
    # an owner graded UNKNOWN beside a raster the codec decoded out of this
    # payload is the contradiction `tests.test_gen23vehicleexport` pins in both
    # directions. Ownership is the header's fact (`vehicle_native_raster`, as
    # `capability()` asks it); whether it decodes is the detail's. Not editable:
    # no Xbox paint writer exists.
    native = vehicle_native_raster(model) if vehicle_texture(model) is None \
        else None
    if native is not None:
        raster, count = native
        return rr.Provenance(name, [rr.Resource(
            "paint", "body, body parts and wheels", rr.LOCAL,
            evidence="CB4VehicleData.mpTexture resolves to an NV2A D3D texture "
                     "resource inside this payload; %s %dx%d, %s, "
                     "read by model.gen23raster"
                     % (raster.format_label, raster.width, raster.height,
                        counted(count, "palette")),
            source="this file", consumers=1, editable=False,
            detail="decoded for viewing and export and carried byte for "
                   "byte; no Xbox paint writer exists, and which shader "
                   "register samples it is not established on Xbox"),
            rr.Resource(
            "native vehicle appearance", "decoded meshes", rr.UNKNOWN,
            "Other material/register values are carried; global glass and "
            "underside ownership and shader linkage are not established on "
            "Xbox.",
            editable=False, detail="The vehicle's own paint raster is the "
                                   "only texture this adapter decodes.")])
    if getattr(model, "render_encoding", "unknown") != "ps2-dma":
        return rr.Provenance(name, [rr.Resource(
            "native vehicle appearance", "decoded meshes", rr.UNKNOWN,
            "Native material/register values are carried; this adapter does not "
            "establish texture pixels, palette interpretation, global texture "
            "ownership, or shader consumer linkage.",
            editable=False, detail="Geometry projection and texture authoring are separate capabilities.")])

    tex = vehicle_texture(model)
    palettes = vehicle_palettes(model)
    if tex is not None:
        # **Ownership and representation are different claims.** The raster is
        # in this file either way, so the paint is LOCAL either way; whether
        # the SDK can turn it into pixels is a second question and the detail
        # answers it separately rather than downgrading the owner.
        ps2 = paint_is_ps2(model, tex)
        # **`editable` is what a surface gates on, so it is asked and not
        # asserted.** It read False on every vehicle, which was true while
        # nothing wrote a `CGtTexture` back and became a false gate the moment
        # `model.vehicleskin` did: a real capability the product could not
        # reach. Ask the writer whether it accepts *this* file rather than
        # deciding from the platform — `skin_or_none` refuses a PSP palette, an
        # Xbox car with no raster, a compressed payload and a record whose CLUT
        # block table does not resolve, each with its own sentence, and no
        # second copy of those four rules belongs here.
        from ..model import vehicleskin
        writable = vehicleskin.skin_or_none(model) is not None
        out.append(rr.Resource(
            "paint", "body, body parts and wheels", rr.LOCAL,
            evidence="CB4VehicleData.mpTexture resolves to a CGtTexture inside "
                     "this payload; %dx%d at %d bpp, %s. All 413 "
                     "v0x1F rasters pass the PS2 CLUT alpha invariant with "
                     "zero bad entries."
                     % (tex.width, tex.height, tex.depth,
                        counted(len(palettes), "palette")),
            source="this file",
            mechanism="mu8TextureIndex == 0 -> mauTex0Registers[0]",
            consumers=1, editable=writable,
            detail=("%s; mn8ColourPalette picks one by moving the "
                    "GS CBP register. The pixels and every palette are "
                    "writable through model.vehicleskin; the body color alone "
                    "is model.vehiclepaint's"
                    % counted(len(palettes), "palette")) if writable else
                   ("%s; mn8ColourPalette picks one by moving the "
                    "GS CBP register. %s" % (counted(len(palettes), "palette"),
                                             vehicleskin.refusal_of(model)))
                   if ps2 else
                   "the raster is in this file and its palette is not a PS2 "
                   "CLUT, so the pixels are not decoded here -- identity is "
                   "local, the representation is another platform's"))
    else:
        out.append(rr.Resource(
            "paint", "body, body parts and wheels", rr.VARIANT_SPECIFIC,
            evidence="mpTexture does not resolve to a readable RwRaster on "
                     "this file. Measured across the corpus, a plausible "
                     "raster header does not resolve through this texture adapter; "
                     "this is a decode limit, not evidence that paint is absent",
            variant="platform",
            mechanism="mu8TextureIndex == 0 -> mauTex0Registers[0]"))

    used = set()
    for _lod, o in model.objects():
        for mesh in o.meshes:
            used.add(mesh.texture_index)
    for slot in (1, 2, 3, 4):
        label, member = TEXTURE_SLOTS[slot]
        runtime = slot in (3, 4)
        if slot not in used and not runtime:
            continue
        out.append(rr.Resource(
            label, "underside" if slot == 1 else "glass", rr.GLOBAL,
            evidence="BeginVehicleRendering copies %s into "
                     "mauTex0Registers[%d]; CB4GraphicsManagerBase::Prepare "
                     "fills it by searching for the name %r. The name occurs "
                     "in no .bgv in the corpus."
                     % (member, slot, label),
            source=GLOBAL_TEXTURE_DICTIONARY,
            mechanism=("mu8TextureIndex == %d, written at run time by the "
                       "damage state" % slot) if runtime
                      else "mu8TextureIndex == %d" % slot,
            consumers="every vehicle in this build",
            detail=None if not runtime else
            "no shipped file carries this index; RenderVehicle writes it"))

    out.append(rr.Resource(
        "environment map", "reflection", rr.DERIVED,
        evidence="CB4VehicleRenderer.mEnvMapCameraMatrixInverted and "
                 "mpReflectivityData; the map is a render target built from "
                 "the sky dome each frame, so there is no file",
        mechanism="not selected by mu8TextureIndex"))

    shadow = [s for s in (2, 3) if model.object_pointers[s]] \
        if len(model.object_pointers) > 3 else []
    if shadow:
        notes.append(
            "mpShadowBodyObject and mpShadowWheelObject carry one mesh each "
            "and are drawn by CB4ShadowRenderer, which does not consult "
            "mauTex0Registers; their mu8TextureIndex reads 0 on 372 of 372 "
            "v0x1F files and is not a binding")
    # Corrected 2026-11-12. This note read "mapESMs[2] at +8556 is declared
    # and unread (T422)" until then; `model.soundesm.read_region` reads both
    # blocks (T422 is RESOLVED), so the sentence was stale, not wrong when
    # written.
    notes.append(
        "mapESMs[2] at +8556 is read by model.soundesm; "
        "mpTextureColourOverlay is NULL on all 413 v0x1F files and the field "
        "does not exist below 0x1F")
    return rr.Provenance(name, out, notes)


def _no_geometry_why(model):
    """Why this file projects no geometry -- **about this file, not its class**.

    The sentence this replaced read *"the objects decode and none of them
    yields geometry on this platform; only PS2 records a DMA chain"*, and on
    the file a tester is most likely to be holding it was false in its first
    clause. MEASURED 2026-09-11 on `PVEH/COMP/CAR1.BGV` of Burnout 3 (Retail)
    (PAL) (EA-091) (Xbox): the objects did **not** decode -- `objects_refused`
    is set and `populated_lods` is 0 -- and this is the whole sentence the
    Explorer and `tools.assetexport` show, because `capability()` stops at
    PROJECT and `Capability.why` is the stopped-at stage's reason. A refusal
    that misdescribes the file it refuses costs the reader the one thing it
    was for.

    The platform comes from `bgvmodel.payload_platform`, which reads it out of
    the payload, so this sentence and `bgvwrite.writable`'s cannot drift apart.
    Naming a platform is knowledge and not capability: this SDK reads all four
    and writes only PS2, which the sentence says out loud rather than leaving
    the reader to infer it from a missing writer.
    """
    got = bgvmodel.payload_platform(model)
    named = ("" if got.platform in ("ps2", bgvmodel.PLATFORM_UNKNOWN) else
             "; no native geometry projection succeeded for this %s payload"
             % bgvmodel.platform_phrase(got.platform))
    if model.objects_refused:
        # No `named` here: `objects_refused` already carries the platform
        # sentence from its one owner, and appending a second copy is how the
        # prefix in `bgvwrite.writable` came to say "do not tile" twice.
        return ("not one object record was decoded, so there is nothing to "
                "project: %s" % model.objects_refused)
    return ("the object directory decodes, but the native render adapter yields "
            "no geometry; %s%s"
            % (got.basis, named))


def capability(obj):
    """What can be done with *this* vehicle container.

    Answers in `model.assetcapability`'s shape, the same one `codecs.tra`
    uses, so the Explorer, the export verdict and the capability page treat a
    Generation 2/3 vehicle exactly as they treat a traffic library — and none
    of them needed a line of new code for it.
    """
    from ..model import assetcapability as cap_mod

    title, platform = BGV_TITLE.get(obj.version, ("", ""))
    family, _size = bgvmodel.family_of(obj.version)
    label = "%s 0x%02X" % (family or "unrecognised", obj.version)
    cap = cap_mod.Capability("bgv", label, title=title, platform=platform,
                             revision=obj.version)
    cap.reach(cap_mod.IMPORT, True)
    if family is None:
        cap.reach(cap_mod.DECODE, False,
                  "version 0x%02X is not one of the six this corpus holds, so "
                  "nothing is claimed for it" % obj.version)
        return cap
    cap.reach(cap_mod.DECODE, True)

    model = VehicleContainerCodec().model_of(obj)
    if model is None:
        cap.reach(cap_mod.INSPECT, False,
                  "the payload does not decode as CB4VehicleData: its LOD "
                  "table yields no objects, so the records are refused rather "
                  "than read as noise")
        return cap
    # **INSPECT is "the items inside it read".** A payload whose object
    # records were withheld (`objects_refused`) has a header and a LOD
    # table and not one item a person can look at, so the stage is false
    # and its reason is the refusal itself -- which names the platform
    # that wrote the bytes (E-3, 2026-09-12). Until then the stage said
    # True on every Xbox and Xbox 360 vehicle and only PROJECT confessed.
    if model.objects_refused:
        cap.reach(cap_mod.INSPECT, False, model.objects_refused)
    else:
        cap.reach(cap_mod.INSPECT, True)

    scene = bgvmodel.model_scene(model)
    meshes = len(scene.meshes) if scene else 0
    cap.reach(cap_mod.PROJECT, bool(meshes),
              "" if meshes else _no_geometry_why(model))
    # **Per file, and derived rather than tabulated.** `writable()` is the one
    # authority; asking it here is what made this block widen from one version
    # to five without an edit. Measured 2026-08-14 over 2,615 files: 1,145
    # export and re-emit byte for byte (0x14 214, 0x15 122, 0x17 252, 0x1D 144,
    # 0x1F 413), 1,470 refuse with a reason. **Corrected 2026-08-14**: this
    # comment said 110 and 214 for 0x15 and 0x17, which are those versions'
    # **PROJECT** counts — files yielding geometry, PS2 only — and not their
    # EXPORT counts. Two columns of the same matrix, close enough to be
    # mistaken for each other, and the mix-up did not sum to its own total. A single flag on the codec would
    # have to pick one answer for six version words and be wrong about five.
    from . import bgvwrite
    exports, why_not = bgvwrite.writable(obj)
    cap.reach(cap_mod.EDIT, exports, "" if exports else BGV_NO_WRITER)
    cap.reach(cap_mod.EXPORT, exports, "" if exports else why_not)
    cap.reach(cap_mod.ROUND_TRIP, exports,
              "" if exports else BGV_NO_WRITER)
    # **Never derived, and the writer landing did not move it — an
    # OBSERVATION did.** 0x1F re-emitting byte for byte still says nothing
    # whatever about whether the engine would load it, and this project holds
    # the counter-example: a `.bgd` that round-trips exactly and hangs the
    # game because its banner is not in the executable. Only an observation
    # may move this column, and on 2026-09-11 one was made. T409.
    #
    # **What was observed, so a reader can re-derive it rather than trust it.**
    # A `.bgv` written by the INTEGRATED product's own route -- the three
    # adapter calls the Explorer's texture page makes, not the proof of
    # concept's writer -- was placed at `/PVEH/COMP/CAR1.BGV` by
    # `tools.discreplace` (775 files compared, 1 changed, 0 corrupted, 0 lost,
    # IN_PLACE at LBA 516578) and the resulting image was booted under PCSX2.
    # On the Select Car screen, COMPACT SERIES / COMPACT TYPE 1, both wheel
    # discs and a band along the lower body are the palette entry the SDK
    # wrote; on a retail control at the same screen and the same point of the
    # camera orbit they are silver and undecorated, and the two neighbouring
    # cars are unchanged in both frames -- so the change is confined to the
    # one file that was replaced.
    #
    # Measured at frozen tree `a47c1b15c4d7f7d1`. Image
    # `4aebbea79823e10ab4d2cfe3893c86ae4eb9076d2781d03f7f08b419203f341a`
    # against retail `adef8a4cdb3210ce9cfa58f2b4d281772590621741b0235a6d06e6d5fc2f390a`.
    # The comparable frames are `a-skin-04-compact1-side.png` and
    # `a-retail-04-compact1-side.png`, whole and uncropped.
    # Register RC-T7; `reconciliation/stage10/10R-1-the-runtime-pass.md` §2.
    #
    # **This is one observation, and the sentence says so.** One vehicle, one
    # title, one emulator, one build. It is what the column asks for -- a file
    # this SDK wrote, loaded by the game -- and it is not a claim that every
    # `.bgv` this SDK writes will load.
    #
    # **And one observation reaches exactly its own population.** The
    # reach was unconditional from 2026-09-11 to 2026-09-12, and
    # `Capability.problems()` answered "RUNTIME is true but EXPORT, which
    # it needs, is not" on 3,805 of the corpus's 7,039 vehicles -- every
    # file the writer refuses, on which no written file exists to have
    # been loaded -- and the PS2 v0x17 observation reached 0x14, 0x15,
    # 0x1D, 0x1F and 0x25 as well. `REQUIRES` says the engine can only
    # have loaded something the SDK could write; `writable()` already
    # confines that to PS2 payloads, and the version is the observation's.
    observed = (exports and obj.version == RUNTIME_OBSERVED_VERSION
                and bgvmodel.payload_platform(model).platform
                == RUNTIME_OBSERVED_PLATFORM)
    cap.reach(cap_mod.RUNTIME, observed,
              RUNTIME_OBSERVATION if observed
              else _no_runtime_why(obj, model, exports))

    if exports:
        cap.declare("mesh texture", cap_mod.AUTHORED,
                    "CB4VehicleMesh.mu8TextureIndex -- which texture a mesh "
                    "draws with. One byte, authored rather than derived, and "
                    "it takes 3 distinct values across the 31,927 meshes of "
                    "this version's corpus")
    encoding = getattr(model, "render_encoding", "unknown")
    native_edit = False
    if encoding == "xbox-indexed24":
        from . import bgvxboxwrite
        native_edit = bgvxboxwrite.writable(model)[0]
    cap.declare("geometry", cap_mod.AUTHORED if native_edit else cap_mod.UNREAD,
                "Xbox native return permits bounded positions and UVs; topology is carried."
                if native_edit else
                "Imported PS2 render geometry is carried by field editing; fresh B3 "
                "geometry generation uses the separate vehicle-project surface. "
                "PSP geometry projects read-only; Xbox 360 GPU geometry remains opaque.")
    cap.declare("bounds", cap_mod.DERIVED if exports else cap_mod.UNREAD,
                "B3 PS2 generation derives header and part boxes from placed geometry; "
                "bounded native returns refuse expansion outside carried bounds")
    cap.declare("placement", cap_mod.AUTHORED if exports else cap_mod.UNREAD,
                "wheel and part matrices decode separately from the main rig at +112; "
                "PS2 field editing validates placements, while native Xbox/PSP returns "
                "do not permit moving logical instances")
    cap.declare("roster", cap_mod.STRUCTURAL,
                "the internal LOD/object directory needs a validated relayout; "
                "the runtime vehicle roster belongs to VLIST and executable tables")
    # **Say which texture.** This category read *"a .bgv names its skin and the
    # raster is not read here"*, which was true and, once the skin decoded,
    # would have gone on saying it. It is also the wrong subject: a vehicle
    # samples five textures and owns one, so a single "textures" answer cannot
    # be right about both. `render_resources()` is the per-resource answer;
    # this row grades only the one the file owns.
    tex = vehicle_texture(model)
    psp_skin = _psp_skin(model) if tex is not None else None
    native = vehicle_native_raster(model) if tex is None else None
    if native is not None:
        cap.declare("paint", cap_mod.DERIVED,
                    "the vehicle's own Xbox CGtTexture, %s %dx%d, %s; "
                    "decoded for viewing and export "
                    "(model.gen23raster) and carried -- no Xbox paint writer "
                    "exists" % (native[0].format_label, native[0].width,
                                native[0].height,
                                counted(native[1], "palette")))
    elif tex is None:
        cap.declare("paint", cap_mod.UNREAD,
                    "mpTexture does not resolve through this raster adapter; "
                    "native texture decoding and paint authoring are unavailable here")
    elif psp_skin is not None:
        # PSP: the raster bind both titles share reads this record (GE T8/T4
        # swizzled, 8888 CLUT); `model.pspvehicleskin` owns the reading.
        cap.declare("paint", cap_mod.AUTHORED if psp_skin.writable
                    else cap_mod.DERIVED,
                    "the vehicle's own PSP CGtTexture, %s, %s, %s; %s"
                    % (psp_skin.shape, counted(len(psp_skin.levels), "level"),
                       counted(psp_skin.palette_count, "palette"),
                       "pixels and every palette writable "
                       "(model.pspvehicleskin); edited planes regenerate "
                       "their mip levels" if psp_skin.writable
                       else "decoded and carried: " + psp_skin.why))
    elif not paint_is_ps2(model, tex):
        cap.declare("paint", cap_mod.UNREAD,
                    "the vehicle's own CGtTexture is here, %dx%d at %d bpp, "
                    "and its palette is not a PS2 CLUT -- every entry's alpha "
                    "would have to be 0..0x80 and is not. The raster is this "
                    "file's; the pixel representation is another platform's "
                    "and no reader claims it"
                    % (tex.width, tex.height, tex.depth))
    else:
        # **The kind was already right and the detail had gone false.**
        # "no encoder writes it back" was true of the SDK until
        # `model.vehicleskin` landed; it was never true of the format, and a
        # detail that outlives its measurement is a sentence the product
        # repeats about itself. Both writers are named because there are two
        # and they are not interchangeable: `vehicleskin` substitutes bytes an
        # author drew — any pixel, any palette entry — and `vehiclepaint`
        # changes a scheme's body color through the game's own paint model,
        # keeping the shading ramp and leaving lamps, glass and decals alone.
        # RC-T6.
        #
        # Asked per file rather than stated for the version: `paint_is_ps2` is
        # necessary and not sufficient — a record whose CLUT block table does
        # not resolve is a PS2 raster the writer still refuses — and a category
        # that promised a write on a file nothing can write is the same defect
        # one branch further on.
        from ..model import vehicleskin
        refusal = vehicleskin.refusal_of(model)
        cap.declare("paint", cap_mod.AUTHORED,
                    "the vehicle's own CGtTexture, %dx%d at %d bpp with %s; %s"
                    % (tex.width, tex.height, tex.depth,
                       counted(len(vehicle_palettes(model)), "palette"),
                       refusal or "pixels and every palette writable "
                                  "(vehicleskin); body color through the "
                                  "paint model (vehiclepaint)"))
    if encoding == "ps2-dma":
        cap.declare("glass", cap_mod.ABSENT,
                    "the window texture is not in this file. mu8TextureIndex 2 "
                    "selects mauTex0Registers[2], which the graphics manager "
                    "fills from %s by the name 'UnbrokenGlass' -- a global shared "
                    "by every vehicle in the build" % GLOBAL_TEXTURE_DICTIONARY)
    else:
        cap.declare("glass", cap_mod.UNREAD,
                    "native glass identity may decode, but texture and shader consumer "
                    "linkage are not established by the PS2 resource contract")
    return cap


class VehicleContainer(object):
    """One `.bgv`/`.btv`: its version, its byte order, and its payload."""

    __slots__ = ("version", "big_endian", "compressed", "stored_size",
                 "payload", "source", "_model")

    def __init__(self, version, big_endian, compressed, stored_size, payload,
                 source=b""):
        self.version = version
        self.big_endian = big_endian
        self.compressed = compressed
        #: Length of the file as it sits on disc, compressed or not.
        self.stored_size = stored_size
        #: The inflated bytes when compressed, else the file's own bytes.
        self.payload = payload
        #: The original file, kept so nothing has to be re-read to rebuild.
        self.source = source
        #: Lazily-decoded `bgvmodel.VehicleModel`, or False once a decode has
        #: been tried and refused. `None` means "not tried yet".
        self._model = None

    @property
    def payload_size(self):
        return len(self.payload)

    @property
    def expansion(self):
        """Inflated size over stored size, or None when uncompressed."""
        if not self.compressed or not self.stored_size:
            return None
        return len(self.payload) / float(self.stored_size)

    @property
    def version_name(self):
        return KNOWN_VERSIONS.get(self.version, "not seen in this corpus")

    @property
    def version_titles(self):
        """The games that carry this version. Never mixed with platforms."""
        return carriers_of(self.version)[0]

    @property
    def version_platforms(self):
        """The consoles that carry this version. Never mixed with games."""
        return carriers_of(self.version)[1]

    @property
    def byte_order(self):
        return "big-endian" if self.big_endian else "little-endian"

    @property
    def material_names(self):
        """This vehicle's materials — delegated to the decoded payload.

        **A container is what `parse` returns, so a container is what the
        relationship layer asks.** `knowledge.relations_asset._own_rasters` is
        written against a codec's parse result and binds any embedded raster
        whose label one of that result's material names matches; a `.pc1`
        answers because its parse result *is* its model, and a `.bgv` answered
        nothing because its parse result is one level above it.

        Delegating rather than restating: `bgvmodel.VehicleModel` owns the
        vocabulary and this only forwards, so the container cannot come to
        disagree with the payload it holds. A payload that does not decode has
        no materials to declare and says so with an empty list, which is the
        same answer a car with no object chain should give.
        """
        model = VehicleContainerCodec().model_of(self)
        return model.material_names if model is not None else []

    def __repr__(self):
        return "VehicleContainer(v0x%02X, %s, %s, %d B)" % (
            self.version, self.byte_order,
            "zlib" if self.compressed else "stored", self.payload_size)


def _read_version(blob):
    """(version, big_endian) from an inflated buffer, or (None, None).

    The word is read both ways and the *smaller* plausible reading wins. That
    works because a version is a small number and its byte-swap is a huge one:
    0x25 swaps to 0x25000000, so the two readings can never both be plausible
    and the choice is never a coin toss.
    """
    if len(blob) < 4:
        return None, None
    le = struct.unpack_from("<I", blob, 0)[0]
    be = struct.unpack_from(">I", blob, 0)[0]
    if le <= MAX_PLAUSIBLE_VERSION:
        return le, False
    if be <= MAX_PLAUSIBLE_VERSION:
        return be, True
    return None, None


class VehicleContainerCodec(Codec):
    name = "bgv"
    ext = (".bgv", ".btv")
    platform = "any"
    schema = None
    round_trip_proven = False       # see the module docstring: deliberately

    def sniff(self, blob):
        """**No content test. Deliberately, after three attempts.**

        This method took three tries and the answer turned out to be "do not
        guess", which is worth recording in full because each attempt failed for
        a different and instructive reason.

        1. *Any small leading word in either byte order.* A range check dressed
           as a structural test. The capability matrix caught it claiming **431
           files** — 320 `.dat`, 57 `.bin`, and a tail of `.pgs`, `.sr2`,
           `.xml`, `.map`. Almost every binary file begins with a small number.
           Known Issue 5, for the third time in this project's history.

        2. *The zlib signature.* Better — a real signature — and still wrong.
           The audit's regression diff caught it claiming three `static.dat`
           files, because **Burnout 3-era world data on Xbox 360 is also
           zlib-compressed**. A compression wrapper says how a file is stored,
           never what it is.

        3. *Inflate, then require a plausible version.* Also wrong, and this is
           the interesting one: X360 `static.dat` inflates to a buffer beginning
           `00 00 00 3C` — big-endian 60, which is exactly as version-shaped as
           anything a `.bgv` carries. **Two formats, one compression, one
           platform, and leading words drawn from the same small range.** No
           content test at this level can separate them, because there is nothing
           there to separate.

        So `.bgv` and `.btv` are claimed by their **extension** and nothing else.
        Both are specific enough for that to be safe, which is why neither is in
        `weak_ext` — unlike `.bin` or `.dat`, where an extension claim would be
        the same mistake in a different costume.

        The finding this produced is bigger than the codec: **zlib on Xbox 360 is
        a platform decision applied across formats**, not a property of the
        vehicle container. See FORMAT_EVOLUTION_MATRIX.md and
        ASSUMPTION_CHANGES.md A6.
        """
        return False

    def parse(self, blob, ctx=None):
        compressed = blob[:2] == ZLIB_MAGIC
        payload = blob
        if compressed:
            try:
                payload = zlib.decompress(blob)
            except zlib.error as e:
                # **A truncated compressed vehicle is still a truncated
                # vehicle**, and this branch used to say otherwise. zlib's
                # own error names the condition — "incomplete or truncated
                # stream", its error -5 — and raising a plain `BinaryError`
                # sent it to `diagnostics.rejected`, which told the user they
                # had found an *undocumented format variant*. That is the P-2
                # defect exactly, on the one version the P-2 repro could not
                # reach: 0x25 is the only compressed form, so a fix measured
                # on an uncompressed PS2 file leaves Xbox 360 saying the wrong
                # sentence. Found by the truncation matrix, not by reading.
                #
                # A stream that fails for another reason is **not** promoted:
                # that is damage to bytes that are present, a different claim
                # with a different action, and this codec does not yet have
                # evidence to tell the two apart beyond what zlib reports.
                if "incomplete or truncated" in str(e).lower():
                    raise IncompleteFile(
                        "the compressed vehicle stream ends early: %s" % e,
                        offset=0, path="bgv/zlib",
                        code="BGV_ZLIB_TRUNCATED")
                raise BinaryError(
                    "the file begins with a zlib header and does not inflate: "
                    "%s" % e, offset=0, path="bgv/zlib")
        version, big = _read_version(payload)
        if version is None:
            raise BinaryError(
                "no plausible version word: the first four bytes read as "
                "0x%08X little-endian and 0x%08X big-endian, and a version is "
                "expected to be at most 0x%02X"
                % (struct.unpack_from("<I", payload, 0)[0] if len(payload) >= 4
                   else 0,
                   struct.unpack_from(">I", payload, 0)[0] if len(payload) >= 4
                   else 0,
                   MAX_PLAUSIBLE_VERSION),
                offset=0, path="bgv/version")
        # **A plausible version word is not a whole vehicle, and until
        # 2026-08-27 it was the only thing this method checked.** A retail
        # `.bgv` truncated to 512 bytes — or to 4 — kept its version at +0,
        # so it parsed, and the Explorer showed a container announcing
        # "Burnout 3 vehicle, little-endian" about a file with no vehicle in
        # it. At 4,096 bytes it went further and produced a `VehicleModel`
        # with no materials: a **semantic object built out of absent bytes**,
        # which is the one outcome the contract forbids outright (P-2).
        #
        # The laws are `bgvmodel`'s, because that module owns the layout
        # constants they are derived from — restating them here is the
        # two-owners defect this project keeps finding. Refusing *here* rather
        # than only in `bgvmodel.parse` is what makes the file refuse: a
        # `model_of` failure is caught and returned as `None`, which is how a
        # truncated file came to look like a vehicle whose geometry merely
        # did not decode.
        problem = bgvmodel.structural_problem(
            payload, ">" if big else "<")
        if problem is not None:
            raise IncompleteFile(
                "this file is not a complete vehicle: %s" % problem[1],
                offset=0, path="bgv/structure", code=problem[0])
        return VehicleContainer(version, big, compressed, len(blob), payload,
                                source=blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        where = "bgv"
        c.warn(obj.version in KNOWN_VERSIONS, "BGV_UNKNOWN_VERSION",
               "version 0x%02X is not one of the five the corpus holds "
               "(0x15, 0x17, 0x1D, 0x1F, 0x25)" % obj.version,
               "bgv.version", where)
        # Two agreements between independently-read properties. Both hold on
        # 954 of 954 today, which is what makes them worth checking rather than
        # assuming.
        c.error(obj.big_endian == (obj.version in BIG_ENDIAN_VERSIONS),
                "BGV_ENDIAN_VERSION_DISAGREE",
                "version 0x%02X was read as %s; every 0x%02X in the corpus is "
                "%s" % (obj.version, obj.byte_order, obj.version,
                        "big-endian" if obj.version in BIG_ENDIAN_VERSIONS
                        else "little-endian"),
                "bgv.version", where)
        c.warn(obj.compressed == (obj.version in COMPRESSED_VERSIONS),
               "BGV_COMPRESSION_VERSION_DISAGREE",
               "version 0x%02X is %s; in this corpus only 0x25 is compressed"
               % (obj.version, "compressed" if obj.compressed else "stored"),
               "bgv.compression", where)
        if obj.compressed:
            c.error(obj.payload_size > obj.stored_size, "BGV_NO_EXPANSION",
                    "the inflated payload (%d B) is not larger than the stored "
                    "file (%d B)" % (obj.payload_size, obj.stored_size),
                    "bgv.compression", where)
        c.count("payload_bytes", obj.payload_size)
        # **Unmodelled BY THIS CODEC is not unmodelled by the project, and
        # saying the second was a false statement about the format.** This
        # sentence read *"mesh, LODs, textures, deformation, physics and
        # external references, none of them located yet"*, and every one of
        # those is located: `codecs.bgvmodel` decodes them, `model.carbuild`
        # writes them, and a whole-roster census walked all six on 536 of 536
        # Burnout 3 PS2 vehicles on 2026-09-02. It was true when the container
        # codec was written and had been shown to every modder opening a car
        # ever since — while the product beside it was building one for them.
        #
        # The honest claim is about ownership: this codec understands a
        # header and carries a payload another module owns. That keeps the
        # ledger unflattering, which is the point of it, without telling the
        # user the payload is a mystery.
        c.unmodelled(obj.payload_size - 4,
                     "vehicle container payload -- carried verbatim by this "
                     "codec, which is what makes a byte-exact rebuild "
                     "possible without re-deriving it. The mesh, LODs, "
                     "textures, deformation, physics and external references "
                     "inside it are modeled by `codecs.bgvmodel` and written "
                     "by `model.carbuild`; they are not this container's "
                     "bytes to account for")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        """Byte accounting: four bytes understood, the rest carried.

        Added because Explorer's capability report said `byte-accounting=absent`
        for this codec, which is the Part XI check doing its job — a codec that
        parses and cannot say which bytes it accounted for has not finished.

        The ledger is deliberately unflattering. On a stored file it is 4 bytes
        interpreted against up to half a megabyte carried; on a compressed one the
        *whole file* is one opaque span, because the offsets a reader would want
        are inside the inflated buffer and nothing here maps them back. Saying so
        is the point: `modelled_fraction` is a number to drive up, not a claim.
        """
        from ..core import spans as spans_mod
        led = spans_mod.SpanLedger(len(blob))
        # **`own()` is INTERPRETED and `carry()` is CARRIED, and the difference
        # is the whole point of `modelled()`.** Both branches below used to
        # `own()` bytes this codec explicitly does not model — so `.bgv` read
        # **100.00% modeled** across 1,372 files while understanding four
        # bytes of each. A completeness metric that reports total success for
        # an opaque blob is worse than no metric, because it retires the
        # question. Measured after the fix: 0.00%.
        if obj.compressed:
            led.carry(0, len(blob), "bgv/zlib",
                      grade=provenance.OBS,
                      detail="zlib stream inflating to %d bytes; the version "
                             "was read from inside it, but no offset in this "
                             "file maps to anything" % obj.payload_size)
            return led.seal()

        # **The payload is no longer opaque.** `bgvmodel` decodes it as
        # `CB4VehicleData` and can say which bytes it accounted for, so this
        # ledger asks it rather than carrying half a megabyte in one span. The
        # remainder is still carried and still counted against the codec --
        # textures, the hull, the bone matrices and the value database are
        # located and not modeled, and the modeled fraction says so.
        model = self.model_of(obj)
        if model is not None:
            # The model's header claim includes the version at bytes 0..4.
            bgvmodel.own_spans(model, led, base=0)
        else:
            led.own(0, 4, "bgv/version", grade=provenance.OBS,
                    claim="bgv.version", editability=spans_mod.IMMUTABLE,
                    detail="0x%02X, %s" % (obj.version, obj.byte_order))
            if len(blob) > 4:
                led.carry(4, len(blob) - 4, "bgv/payload",
                          detail="the payload did not decode as CB4VehicleData")
        return led.seal()

    def model_of(self, obj):
        """The decoded `CB4VehicleData`, or None when the payload refuses.

        Cached on the container so `spans`, `outline` and `previews` share one
        decode — three walks of the same half-megabyte would be the Explorer's
        problem, not the format's.
        """
        cached = getattr(obj, "_model", None)
        if cached is not None:
            return cached if cached is not False else None
        try:
            model = bgvmodel.parse(obj.payload,
                                   ">" if obj.big_endian else "<")
        except (BinaryError, struct.error):
            obj._model = False
            return None
        obj._model = model
        return model

    def build(self, obj, ctx=None):
        """Re-emit this container. `codecs.bgvwrite` owns the layout.

        **`round_trip_proven` stays False and that is not an oversight.** It is
        a claim about the *codec*, which spans several native platform encodings.
        Setting it globally would advertise PS2 writing on Xbox, PSP, and
        Xbox 360. `capability()` answers per file instead, and
        that is the distinction the traffic library had to learn the expensive
        way.
        """
        from . import bgvwrite
        return bgvwrite.build(self, obj, ctx)

    def scene(self, obj, lods=None):
        """The vehicle's decoded geometry as a `model.mesh.Scene`.

        **Present so this codec is not invisible the way `codecs.tra` was.**
        `model.scenesource.scene_codecs()` selects on `hasattr(type(c),
        "scene")`, and four modules -- the export verdict, `core.verbs`, the
        Blender path and the Explorer -- ask it. A decoder without this method
        is reported as *"no registered codec produces geometry"* however much
        it decodes, which is exactly what happened to the traffic library
        while it was meshing 407 objects.

        Projection and native writing are separate permissions. The per-file
        generic capability answers for the PS2 writer; bounded Xbox Blender
        return has its own writer contract and PSP remains read-only.

        **One level of detail, chosen by `detail_lod`, and that is a
        presentation decision made once.** A car declares up to five and this
        returned all of them, so every surface that renders a scene — the 3D
        view, the Objects tab's statistics, the OBJ export — drew four whole
        cars standing in the same place. The bundle had already been corrected
        to carry the finest and to say which; leaving the codec returning all
        five meant the Explorer and the export disagreed about what a car looks
        like, which is two answers to one question.

        **The other levels are not hidden, they are not drawn.** `outline()`
        walks and reports every LOD, `vehicle.json` carries every object of
        every LOD with its offsets, and `lods` here takes any selection a
        caller wants — so inspection and export reach all five and only the
        picture is opinionated. A caller passing `lods` explicitly gets exactly
        that and no default is applied, which is what a LOD selector would use.
        """
        from ..model import mesh as mesh_mod
        model = self.model_of(obj)
        if model is None:
            return mesh_mod.Scene(name="vehicle")
        if model.version == 0x25 and model.endian == ">":
            # The Xbox 360 vehicle assembles by the same rule as PS2, from
            # the same fields 144 bytes further on, and each mesh names the
            # textures it samples (`bgvx360render`, 2026-12-23).
            from . import bgvx360render
            return bgvx360render.vehicle_scene(model, lods)
        if lods is None:
            finest = bgvmodel.detail_lod(model)
            lods = [finest.level] if finest is not None else None
        return bgvmodel.model_scene(model, lods)

    def previews(self, obj, ctx=None):
        """Geometry, the vehicle's anchors, and its paint in every color.

        **A codec may not decode something and then not offer it.** The paint
        decodes on 413 of 413 v0x1F files and this method used to return
        `SCENE` alone, which is the failure `psw.previews` already had to have
        corrected — 1,703 rasters held in a field while the Image tab was
        empty. `mpaTagPoints` was the same shape and is the third kind here
        now (register row RC-V17): `bgvmodel.tag_points` has decoded both
        families for weeks, `blender.scenebuild` already builds a `tag_points`
        group out of it, and the Explorer had no kind for a point to arrive
        through — so the one surface a person actually looks at was the one
        surface that could not see them.

        **They are a separate kind and not part of `SCENE`**, for the reason
        `core.preview.VolumeTrack` gives about extents: a point folded into
        the geometry would be counted by the exporter, by the fidelity audit
        and by every vertex-count oracle. `MarkersTrack` carries the rest-pose
        caveat and the per-kind reader status with the points.

        **The glass is deliberately not here.** `mu8TextureIndex` 2 names a
        renderer register the graphics manager fills from `Data/Global.txd`,
        so a window texture is not this file's to show. Putting it in a
        vehicle's preview would state exactly the ownership this project just
        measured to be false.
        """
        from ..core import preview as preview_mod
        out = {}
        scene = self.scene(obj)
        if scene.meshes:
            out[preview_mod.SCENE] = scene
        model = self.model_of(obj)
        if model is not None and model.version == 0x25 and model.endian == ">":
            from . import bgvx360render
            tracks = bgvx360render.images(model)
            if tracks:
                out[preview_mod.IMAGE] = tracks
            markers = vehicle_markers(model)
            if markers is not None and markers.drawable:
                out[preview_mod.MARKERS] = [markers]
            return out
        markers = vehicle_markers(model) if model is not None else None
        if markers is not None and markers.drawable:
            out[preview_mod.MARKERS] = [markers]
        tex = vehicle_texture(model) if model is not None else None
        native = vehicle_native_raster(model) if tex is None else None
        if native is not None:
            raster, count = native
            out[preview_mod.IMAGE] = _bank_tracks(
                model, raster.offset, count,
                "Xbox %s, NV2A D3D texture resource at mpTexture; "
                "Morton-swizzled indices through palette %%d of %d "
                "(B, G, R, A entries listed from +0x14). Decoded by "
                "model.gen23raster; not writable here."
                % (raster.format_label, count))
        psp_skin = _psp_skin(model) if tex is not None else None
        if psp_skin is not None:
            tracks = _bank_tracks(
                model, vehicle_texture(model).offset, len(psp_skin.schemes),
                "PSP %d-bit, GE swizzled (16-byte x 8-row "
                "blocks), %s; located by the raster's own "
                "pointers relative to the CGtTexture, exactly "
                "as the PSP raster bind reads them. Color %%d "
                "is palette %%d of %d, which +0xB1 selects."
                % (psp_skin.depth, "8888 CLUT" if psp_skin.entries
                   else "8888 direct color", max(1, psp_skin.palette_count)))
            if tracks:
                out[preview_mod.IMAGE] = tracks
            tex = None
        if tex is not None and not paint_is_ps2(model, tex):
            # The header reads and the palette is not a PS2 one. Drawing it
            # anyway would publish noise that looks like a texture, which is
            # worse than showing nothing. See `paint_is_ps2`.
            tex = None
        if tex is not None:
            tracks = []
            _width, palettes = vehicle_clut_layout(model)
            for i, _origin in enumerate(palettes):
                if tex.pixels + tex.width * tex.height * tex.depth // 8 \
                        > len(model.payload) - tex.offset:
                    continue
                tracks.append(preview_mod.ImageTrack(
                    label=paint_label(i, len(palettes)),
                    width=tex.width, height=tex.height,
                    rgba=lambda i=i: vehicle_paint_rgba(model, i),
                    material="paint", paint=i,
                    title=paint_title(i, len(palettes)),
                    note="PS2 %d-bit indexed; pixels and CLUT located by the "
                         "raster's own pointers relative to the CGtTexture. "
                         "Color %d is the 16x16 patch at %s of a %d-entry "
                         "wide CLUT buffer — the position GS block %d "
                         "inverts to, which is what mn8ColourPalette selects "
                         "by moving CBP. This is the only texture the vehicle "
                         "owns -- glass and underside are global."
                         % (tex.depth, i, _origin, _width,
                            (vehicle_palettes(model)[i] // CBP_UNIT_BYTES)
                            if i < len(vehicle_palettes(model)) else 0)))
            if tracks:
                out[preview_mod.IMAGE] = tracks
        return out

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "Vehicle container", kind=outline.CONTAINER, offset=0,
            size=obj.stored_size, grade=provenance.OBS, claim="bgv.version",
            detail="version 0x%02X, %s" % (obj.version, obj.byte_order),
            fields=[
                ("version", "0x%02X (%d)" % (obj.version, obj.version)),
                # **Two rows, because they are two kinds of fact** (S18).
                # `version_name` is still what a one-line caller gets.
                ("carried by (games)", ", ".join(obj.version_titles)
                 or "not seen in this corpus"),
                ("carried by (platforms)", ", ".join(obj.version_platforms)
                 or "not seen in this corpus"),
                ("byte order", obj.byte_order),
                ("compression",
                 "zlib (78 DA), inflates %.2fx" % obj.expansion
                 if obj.compressed else "none -- stored"),
                ("stored size", obj.stored_size),
                ("payload size", obj.payload_size),
                ("payload", "header and native records decoded per platform; "
                            "see render encoding and vehicle correlation scope"),
            ], obj=obj)
        if obj.compressed:
            root.add(OutlineNode(
                "zlib stream", kind=outline.LEAF, offset=0,
                size=obj.stored_size, grade=provenance.OBS,
                claim="bgv.compression",
                detail="%d -> %d bytes" % (obj.stored_size, obj.payload_size),
                fields=[
                    ("inflates", "yes; historical 134-file control, current census 938 files"),
                    ("inner version",
                     "0x%02X, agreeing with the outer reading" % obj.version),
                ]))
        model = self.model_of(obj)
        if model is not None:
            root.fields["render encoding"] = model.render_encoding
            for row in getattr(model, "platform_records", ()):
                root.add(OutlineNode(
                    "LOD%d %s[%d]" % (row["lod"], row["role"], row["slot"]),
                    kind=outline.LEAF, offset=None if obj.compressed else row["offset"],
                    size=row["object_size"] + row["mesh_size"] * row["mesh_count"],
                    grade=provenance.OBS, detail="decoded object directory; GPU payload remains opaque",
                    fields=[("payload offset", row["offset"]), ("meshes", row["mesh_count"]),
                            ("glass mesh index", row["glass_mesh_index"]),
                            ("object bytes", row["object_size"]), ("mesh bytes", row["mesh_size"])]))
        return root

    # No `previews()` override. `core.preview` has volume, audio, image and
    # graph track kinds and no hex kind, and inventing one here to show an
    # undecoded buffer would be adding a viewer concept for a single codec's
    # convenience. Explorer's Hex view already reads the file; what it cannot do
    # is see *through* the zlib wrapper, and that is recorded in
    # CODEC_CAPABILITY_ROADMAP.md rather than papered over.


CLAIMS = (
    provenance.Claim(
        "bgv.version",
        "A .bgv/.btv begins with a small version word. Five values occur: 0x15 "
        "(Burnout 3, PS2 and Xbox), 0x17 (Burnout 3, Dominator, Legends; PS2 "
        "and PSP), 0x1D (Revenge, PS2), 0x1F (Revenge and Dominator, PS2) and "
        "0x25 (Revenge, Xbox 360). Version 0x25 is the only big-endian form. "
        ".bgv and .btv carry identical version distributions.",
        provenance.OBS,
        builds=("PS2 Retail", "Xbox Retail", "X360 Prototype", "PSP Retail"),
        witnesses=(provenance.BURNOUT, provenance.REVERSED,
                   provenance.COMMUNITY),
        tier=provenance.METADATA,
        about="src://format/bgv/version",
        evidence="Measured on all 954 files. The distribution is identical "
                 "between .bgv and .btv title by title and platform by "
                 "platform -- 110/110 at 0x15, 229/128 at 0x17, and so on -- "
                 "which is the measurement behind the community's independent "
                 "description of the two as identical formats. That external "
                 "source also states the first byte is a version and that 0x25 "
                 "is Revenge on Xbox 360, both of which this corpus confirms. "
                 "The byte order is decided by which reading is plausible, "
                 "which is never ambiguous: 0x25 byte-swaps to 0x25000000.",
        reproduce="python -m unittest srcsdk.tests.test_bgv"),
    provenance.Claim(
        "bgv.compression",
        "Version 0x25 .bgv/.btv files are raw zlib streams (78 DA). They "
        "inflate to between 1.80x and 2.52x their stored size, and the "
        "inflated buffer begins with the same version word, read big-endian.",
        provenance.OBS,
        builds=("X360 Prototype",),
        witnesses=(provenance.BURNOUT, provenance.REVERSED,
                   provenance.COMMUNITY),
        tier=provenance.METADATA,
        about="src://format/bgv/compression",
        evidence="**134 of 134 inflate cleanly** with zlib's default settings "
                 "and zero failures. What raises this above 'the bytes happen "
                 "to decompress' is that the inner and outer readings agree: "
                 "every inflated buffer's leading word is 0x25 big-endian, the "
                 "same version the file is catalogued under. A wrong "
                 "decompression would not produce a plausible version at "
                 "offset zero 134 times. Independently predicted by community "
                 "documentation, which reported Revenge 360's files as "
                 "zlib-compressed before this was measured -- recorded as a "
                 "prediction the corpus then confirmed, which is the strongest "
                 "form an external witness can take.",
        reproduce="python -m unittest srcsdk.tests.test_bgv"),
)
VehicleContainerCodec.claims = CLAIMS

register(VehicleContainerCodec)


# ---- the texture route ------------------------------------------------------
#
# **A vehicle's skin is not a flat list of rasters**, which is why this codec
# builds its provider by hand where `codecs.pss` and `codecs.texdict` share
# `texturecapability.flat_provider`. A car is one index plane with up to eight
# 16x16 palettes over it at declared origins inside one PSMCT32 buffer, so
# `textureedit.plan_sites` cannot describe it and `model.vehicleskin` is the
# strided planner that can. RC-T1.
#
# `model.vehicleskin` is imported inside each function rather than at the top:
# it imports this module, and a codec that pulled its own consumer in at import
# time would be a cycle held open by nothing.

def _texture_skin(path):
    """`(container, model, skin)` for one `.bgv`, or raise `SkinRefused`."""
    from ..core import openable
    from ..model import vehicleskin
    codec = VehicleContainerCodec()
    container = codec.parse(openable.read_bytes(path))
    if container.compressed:
        raise vehicleskin.SkinRefused(vehicleskin.COMPRESSED)
    model = codec.model_of(container)
    if getattr(model, "render_encoding", None) == "psp-ge":
        from ..model import pspvehicleskin
        skin = pspvehicleskin.skin_of(model)
        if not skin.writable:
            raise vehicleskin.SkinRefused(skin.why, "PSP_READ_ONLY")
        return container, model, skin
    return container, model, vehicleskin.skin_of(model)


def _skin_module(skin):
    """The writer that owns `skin`: PS2 `vehicleskin` or PSP `pspvehicleskin`."""
    from ..model import pspvehicleskin, vehicleskin
    return pspvehicleskin if isinstance(skin, pspvehicleskin.PspSkin)         else vehicleskin


def _texture_capability(path):
    from ..model import texturecapability as tc
    from ..model import vehicleskin
    answer = tc.TextureCapability(path, "vehicle", __name__, note=tc.CARRIER)
    try:
        _container, _model, skin = _texture_skin(path)
    except vehicleskin.SkinRefused as exc:
        return answer.refuse_all(str(exc))
    except Exception as exc:                                 # noqa: BLE001
        return answer.refuse_all("this file did not read: %s" % exc)
    answer.slots = tuple(
        tc.Slot(scheme.label, skin.width, skin.height, skin.depth,
                skin.entries, skin.schemes_count, True, "")
        for scheme in skin.schemes)
    for verb in (tc.EXPORT, tc.EDIT_PIXELS, tc.EDIT_PALETTE, tc.WRITE_BACK,
                 tc.ROUND_TRIP):
        answer.grant(verb, True)
    answer.grant(tc.RESIZE, False, tc.NO_RESIZE)
    return answer


def _texture_images(path):
    """`{scheme label: Image}`, or `{}` when this car has no writable skin.

    Empty rather than raising, because *"this asset has no editable texture"*
    is a normal answer to a user opening an Xbox car — the same rule
    `tools.textures.editable_images` follows. The **reason** is not lost with
    it: it is on the capability, which is what a surface shows.
    """
    from ..model import vehicleskin
    try:
        _container, model, skin = _texture_skin(path)
    except Exception:                                        # noqa: BLE001
        return {}
    return _skin_module(skin).images_of(model.payload, skin, path)


def _texture_plan(path, images):
    _container, model, skin = _texture_skin(path)
    return model.payload, _skin_module(skin).plan(model.payload, skin,
                                                  images, path)


def _texture_write(path, images, outpath):
    """Substitute into the payload and write it.

    **Every PS2 `.bgv` in the corpus is stored uncompressed**, so its payload
    *is* its bytes and a skin edit is a substitution on the file itself: no
    container is re-encoded, no compressor is involved, and the output's length
    is the input's. The compressed case — Xbox 360, which states no readable
    raster anyway — is refused before it reaches here, in `_texture_skin`.
    """
    from ..model import texturecapability as tc
    from ..model import vehicleskin
    tc._refused(path, outpath)                               # noqa: SLF001
    container, model, skin = _texture_skin(path)
    plan = _skin_module(skin).plan(model.payload, skin, images, path)
    if not plan.substitutions:
        return plan, None
    out = plan.apply(model.payload)
    if len(out) != len(container.source):
        raise ValueError(
            "a skin edit changed the file's length (%d -> %d), which it "
            "cannot do -- every region it writes has a size the record "
            "declares" % (len(container.source), len(out)))
    with open(outpath, "wb") as fh:
        fh.write(out)
    return plan, out


def register_texture_provider():
    """Claim `.bgv` and `.btv` in `model.texturecapability`'s registry.

    `container` is left None: there is no flat site list to hand back, and
    saying so is the honest answer rather than composing a list of one site
    that would then be planned by the wrong planner. RC-T1, RC-T3.
    """
    from ..model import texturecapability as tc
    return tc.register(tc.Provider(
        "vehicle", (".bgv", ".btv"), _texture_capability, _texture_images,
        _texture_plan, _texture_write, "srcsdk.model.vehicleskin"))
