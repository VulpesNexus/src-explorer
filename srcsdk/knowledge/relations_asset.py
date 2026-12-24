"""
srcsdk.knowledge.relations_asset — relationships between the game's own files.

Logical and file identity
-------------------------
`export/assets.py` already draws the distinction this module needs, for one
format, inside the exporter: a texture has a **logical** identity (its
`RwTexture` name, shared across platforms and scenes) and an **instance**
identity (this scene's occurrence of it). The same distinction applies one level
up and the engine states it out loud.

The Aug 5 executable composes asset paths from a prefix:

    %s%s%1x_%02x.bgd        %s%s.PSS        audio\\%.*s.rws

and the corpus is laid out to match, one directory per subject:

    Assets/RACECARS/COUPECS/{COUPECS.RCX, COUPECS.RCF}
    Assets/AUDIO/RACECARS/COUPECS/{COUPECSA.BSM, COUPECSA.RWS,
                                   COUPECSE.BSM, COUPECSE.RWS}
    Assets/TRACKS/FORWARD/APTL/{APTL.PSS, APTL.PSW, APTL.P2W,
                                APTL_0..3.BCD, APTL1_01.BGD, ...}

`APTL1_01.BGD` is `%s%s%1x_%02x.bgd` with prefix `APTL`, digit `1`, byte `01`.
Two independent witnesses — the loader's format string and the shipped layout --
agree that **the directory name is the logical asset and the files in it are its
parts**. So `asset:APTL` is a real thing the engine addresses, not a convenience
this module invented, and `asset:APTL.PSS` is one of its files.

That single relation is what makes a car reach its own engine audio, a track
reach its collision data, and a texture reach the models that use it — none of
which any codec has to know about, because the join happens in the index.

What is *not* claimed
---------------------
Co-location is grouping, not ownership. `INTRO.IVS` sits in every track folder
and is not named for the track; it is recorded as a part with a weaker grade and
a note saying why, rather than being dropped (which would understate the layout)
or promoted (which would claim the file is track-specific when it is not).
"""
import collections
import os

from ..core import provenance
from .model import Ref
from .relations import Producer, Relation, register
from ..core.counts import counted

ORIGIN = "layout"
ORIGIN_CONTENT = "content"
#: A relation a codec established once, with fixtures, and recorded as a claim.
#: Distinct from `content` because nothing was read from the open file to state
#: it — it is true of the format, and the note names the measurement.
ORIGIN_CLAIM = "codec/claim"

#: Suffixes the engine appends to one car's name to make its two sound models.
#: From `codecs.bsm`: slot 0 is the `E` model, slot 1 the `A` model.
_SOUND_SUFFIXES = ("A", "E")


def _stem(name):
    return os.path.splitext(os.path.basename(name))[0]


def _resource_note(res):
    """One sentence about a traced resource, from the resource's own words.

    Composed rather than restated: `role`, `ownership`, `source` and
    `mechanism` are `model.renderresource`'s fields and the codec filled them
    in with its evidence. Writing a sentence here instead would put a second
    account of the same fact in the layer that is meant only to state the
    connection.
    """
    bits = [b for b in (getattr(res, "role", None),
                        getattr(res, "ownership", None)) if b]
    where = getattr(res, "source", None)
    if where:
        bits.append("owned by %s" % where)
    how = getattr(res, "mechanism", None)
    if how:
        bits.append(how)
    return "; ".join(str(b) for b in bits)


def _texture_order(label):
    """Sort `texture 9` before `texture 10`.

    A Generation 2/3 material is named by its raster's *index*, so the label is
    a number wearing a word and lexical order puts `texture 100` second. The
    key is only presentation — the join is by exact label either way — but a
    relations list a person reads in file order is worth two lines.
    """
    head, _sep, tail = label.rpartition(" ")
    return (head, int(tail), "") if tail.isdigit() else (label, 0, label)


@register
class LayoutRelations(Producer):
    """`file part_of logical asset`, and siblings of one logical asset.

    Needs only a path and its siblings, so it works on any build of any title
    without a codec, a database or an executable.
    """

    name = "layout"
    priority = 70

    def available(self):
        return bool(self.ctx is not None and self.ctx.path)

    def relations(self):
        ctx = self.ctx
        path = ctx.path
        folder = os.path.basename(os.path.dirname(path)) or ""
        me = Ref("asset", os.path.basename(path))
        out = []
        if not folder:
            return out
        group = Ref("asset", folder)
        out.append(self._part(me, group, os.path.basename(path), folder))
        for name, _p in ctx.siblings:
            if name.lower() == os.path.basename(path).lower():
                continue
            out.append(self._part(Ref("asset", name), group, name, folder))
        out.extend(self._sound_models(ctx, folder))
        return out

    def _part(self, ref, group, name, folder):
        """One file's membership of its folder's logical asset.

        Two grades, and the distinction is the point. A file whose stem carries
        the folder's name is named by the loader's own template — two
        witnesses. A file that merely sits there has one.
        """
        if _stem(name).upper().startswith(folder.upper()):
            return Relation(
                ref, "part_of", group, ORIGIN, provenance.OBS,
                note="named for this asset; the loader composes this path from "
                     "the same prefix",
                locator=folder)
        return Relation(
            ref, "part_of", group, ORIGIN, provenance.SUP,
            note="co-located with this asset but not named for it, so it is "
                 "shared content addressed by path rather than by name",
            locator=folder)

    def _sound_models(self, ctx, folder):
        """`X.BSM sounded_by X.RWS` — the wave dictionary its layers name.

        `codecs.bsm` states, as a graded claim with fixtures, that every layer
        name in `COUPECSA.BSM` resolves in `COUPECSA.RWS`. That was verified
        once and written down as prose. Here it is a link, derived from the
        pairing rather than re-verified — so it is `SUP`, and the note says
        which claim carries the measurement.
        """
        out = []
        by_stem = {}
        for name, _p in ctx.siblings:
            by_stem.setdefault(_stem(name).upper(), []).append(name)
        mine = os.path.basename(ctx.path)
        for name in [mine] + [n for n, _p in ctx.siblings]:
            if not name.lower().endswith(".bsm"):
                continue
            stem = _stem(name).upper()
            for companion in by_stem.get(stem, ()):
                if not companion.lower().endswith(".rws"):
                    continue
                out.append(Relation(
                    Ref("asset", name), "sounded_by", Ref("asset", companion),
                    ORIGIN, provenance.SUP,
                    note="every layer name in the sound model resolves as a "
                         "wave in this dictionary (claim bsm.layers_are_waves)",
                    locator="same stem"))
        return _dedupe(out)


@register
class BakedRelations(Producer):
    """Format-level relations a codec states about another format's contents.

    `codecs/bsm.py` records — with a fixture test over 16 comparisons on four
    cars, two slots and two builds — that a `.bsm` is baked into every `.rcx`
    at `RaceCarStreamStructure.mapBSMTrees`, offset 3292, byte-identical minus
    its version word. `codecs/rcx.py` contains no reference to `bsm`.

    Retail ships no `.bsm` files at all, so for every retail build the copy
    inside the `.rcx` is the **only** one. Stating the relation is what lets a
    user opening a retail car find its engine audio model at all.
    """

    name = "baked"
    priority = 68

    #: `(container, contained, offset, why)`.
    BAKED = (
        (".rcx", ".bsm", 3292,
         "RaceCarStreamStructure.mapBSMTrees: slot 0 the E model, slot 1 the A "
         "model, slot 2 null on all 26 cars checked. The baked copy is the "
         "standalone file minus its 4-byte version word, byte-identical in 14 "
         "of 16 comparisons"),
        (".rcf", ".bsm", 3292,
         "the same RaceCarStreamStructure as .rcx, so it carries the same "
         "baked sound models"),
    )

    def available(self):
        return True

    def relations(self):
        return [Relation(Ref("format", a), "embeds", Ref("format", b),
                         ORIGIN_CLAIM, provenance.OBS, note=why,
                         locator="+%d" % off)
                for a, b, off, why in self.BAKED]


@register
class ContentRelations(Producer):
    """Relations read out of the parsed file itself.

    This is where "models automatically locating their textures" comes from,
    and it needs no matching logic at all: a `.dff` material names the texture
    it uses, a `.dic` names every texture it holds, and both use the same
    `RwTexture` name. Stating both sides as `asset:<name>` makes the join
    happen in the index — neither codec learns about the other, which is the
    property that has to hold for a future codec to participate for free.
    """

    name = "content"
    priority = 75

    def available(self):
        return self.ctx is not None and self.ctx.model is not None

    def relations(self):
        from ..codecs.psw import require_world_operation
        require_world_operation(self.ctx.model, "texture-relations")
        ctx = self.ctx
        me = Ref("asset", os.path.basename(ctx.path) or "(open file)")
        out = []
        out.extend(self._textures_used(ctx, me))
        out.extend(self._textures_held(ctx, me))
        out.extend(self._world_textures(ctx, me))
        out.extend(self._streamed_world_textures(ctx, me))
        out.extend(self._own_rasters(ctx, me))
        out.extend(self._declared_resources(ctx, me))
        out.extend(self._arena_textures(ctx, me))
        out.extend(self._gen2_track_textures(ctx, me))
        out.extend(self._entries(ctx, me))
        return _dedupe(out)

    # -- what a model uses ---------------------------------------------------
    def _textures_used(self, ctx, me):
        """Texture names named by the materials of a RenderWare stream."""
        model = ctx.model
        try:
            from ..codecs import rwgeometry
            from ..bin import rwchunk
        except Exception:                                   # noqa: BLE001
            return ()
        root = getattr(model, "root", None) or model
        if not hasattr(root, "walk") and not hasattr(root, "children"):
            return ()
        out = []
        for chunk in _walk(root):
            if getattr(chunk, "type_id", None) != rwchunk.ID_GEOMETRY:
                continue
            try:
                mats = rwgeometry.decode_materials(chunk)
            except Exception:                               # noqa: BLE001
                continue
            for i, mat in enumerate(mats):
                tex = getattr(mat, "texture", None) if mat else None
                name = getattr(tex, "name", "") if tex else ""
                if not name:
                    continue
                out.append(Relation(
                    me, "textured_by", Ref("asset", name), ORIGIN_CONTENT,
                    provenance.OBS,
                    note="material %d names this RwTexture" % i,
                    locator="MATERIAL/TEXTURE"))
        return out

    # -- what a dictionary holds --------------------------------------------
    def _textures_held(self, ctx, me):
        model = ctx.model
        # **A car embeds its own skin.** `mpTexture` names it and gives its
        # raster shape, on 44 of 44 files on each of the three platforms, and
        # the name is identical across them for a given car. Stating it here is
        # what turns a material binding from *"nothing holds this"* — which is
        # false, the file does — into *"this file holds it, and the pixels are
        # not decoded"*, which is the true state.
        name = getattr(model, "texture_name", "")
        if name:
            w = getattr(model, "texture_width", 0)
            h = getattr(model, "texture_height", 0)
            d = getattr(model, "texture_depth", 0)
            note = "the car's own skin"
            if w and h:
                note = "%s, %dx%d at %d bpp; pixels not decoded" % (note, w, h, d)
            return [Relation(me, "contains", Ref("asset", name),
                             ORIGIN_CONTENT, provenance.OBS, note=note,
                             locator="mpTexture")]
        descs = None
        for getter in ("descriptors",):
            fn = getattr(model, getter, None)
            if callable(fn):
                try:
                    descs = fn()
                except Exception:                           # noqa: BLE001
                    descs = None
                break
        if not descs:
            return ()
        out = []
        for d in descs:
            name = getattr(d, "name", "")
            if not name:
                continue
            w, h = getattr(d, "width", 0) or 0, getattr(d, "height", 0) or 0
            out.append(Relation(
                me, "contains", Ref("asset", name), ORIGIN_CONTENT,
                provenance.OBS,
                note="%dx%d texture in this dictionary" % (w, h)
                     if w and h else "texture in this dictionary",
                locator="TEXDICTIONARY"))
        return out

    # -- what a static world holds ------------------------------------------
    def _world_textures(self, ctx, me):
        """`APTL.PSS contains asset:APTL_Billbds1` — 160 of them per track.

        A `.pss` is a texture holder and nothing said so, which is the whole
        reason a track exported zero images: `knowledge.resolve` looks for
        something that `contains` a texture of the wanted name, and for world
        textures the answer was always nothing. It is not a `.dic`; the world's
        rasters are embedded in the static world itself, and on PS2 every one
        of them resolves inside the file and decodes.

        Stated only where the pixels are actually there. GameCube declares no
        payload pointer at all — all 16,414 null — and claiming a GC `.pss`
        *contains* a texture would make a binding read `listed` when the honest
        answer is that the platform stores them elsewhere.
        """
        from ..codecs.psw import require_world_operation
        require_world_operation(ctx.model, "texture-relations")
        model = ctx.model
        textures = getattr(model, "rw_textures", None)
        if not textures:
            return ()
        out = []
        # **Held and used are different claims, and a static world makes both.**
        # `contains` is what `resolve` searches to find a texture's pixels;
        # `textured_by` is what says this world's own surfaces use it. Emitting
        # only the first left the Materials pane reporting nothing for a `.pss`
        # that names 149 materials — the file was answering a question nobody
        # asked it. The two counts differ (160 held, fewer used), which is
        # itself worth being able to see.
        used = set()
        codec = ctx.codec
        if codec is not None and hasattr(codec, "texture_by_pointer"):
            try:
                by_pointer = codec.texture_by_pointer(model)
            except Exception:                               # noqa: BLE001
                by_pointer = {}
            for material in getattr(model, "materials", ()) or ():
                tex = by_pointer.get(getattr(material, "texture", 0))
                name = getattr(tex, "name", "") if tex else ""
                if name:
                    used.add(name)
        for name in sorted(used):
            out.append(Relation(
                me, "textured_by", Ref("asset", name), ORIGIN_CONTENT,
                provenance.OBS,
                note="a PSSMaterial in this world names this RwTexture",
                locator="PSSMaterial.mpTexture"))
        for tex in textures:
            name = getattr(tex, "name", "")
            raster = getattr(tex, "raster", None)
            if not name or raster is None:
                continue
            if getattr(raster, "pixels_offset", None) is None:
                continue        # the platform keeps its pixels somewhere else
            w = getattr(raster, "width", 0) or 0
            h = getattr(raster, "height", 0) or 0
            d = getattr(raster, "depth", 0) or 0
            out.append(Relation(
                me, "contains", Ref("asset", name), ORIGIN_CONTENT,
                provenance.OBS,
                note="%dx%d at %d bpp, embedded in this static world" % (w, h, d)
                     if w and h else "texture embedded in this static world",
                locator="PSSStaticWorld.mppTextures"))
        return out

    # -- what a streamed world is painted with -------------------------------
    def _streamed_world_textures(self, ctx, me):
        """`APTL.PSW textured_by asset:APT_Barrier` — the cross-file join.

        **This is the relation that was missing, and it is why a streamed world
        exported no textures.** A `.psw` render record carries no material and
        no texture (`GsPS2RenderObjectPSW` is four words); what it states is
        `PSWStreamPVS.manMatIndices`, and those index the *sibling* `.pss`'s
        `PSSStaticWorld.mpMaterials`, whose `PSSMaterial.mpTexture` names the
        `RwTexture`.

        The join crosses a file boundary, so it lives here rather than in
        `codecs/psw.py` — neither world codec learns about the other, which is
        the property that has to hold. This is also where the material indices
        get checked against the array they index, which the codec deliberately
        could not do on its own.

        A track whose `.pss` is absent contributes nothing and says so through
        absence, exactly like a model whose dictionary this build does not ship.
        """
        from ..codecs.psw import require_world_operation
        require_world_operation(ctx.model, "texture-relations")
        model = ctx.model
        indices = getattr(model, "material_indices", None)
        if not callable(indices):
            return ()
        wanted = indices()
        if not wanted:
            return ()
        stem = _stem(ctx.path)
        static = ctx.sibling(stem + ".PSS") or ctx.sibling(stem + ".pss")
        if static is None:
            return ()
        try:
            from ..codecs import base as codec_base
            from ..core import openable
            got = openable.read(static)
            if got.problem or not got.blob:
                return ()
            codec = codec_base.get_codec("pss")
            world = codec.parse(got.blob,
                                codec_base.Context(source=static))
            by_pointer = codec.texture_by_pointer(world)
        except Exception:                                   # noqa: BLE001
            return ()
        materials = getattr(world, "materials", ()) or ()
        # **How many meshes actually draw with each material**, now that
        # `maPVSlist` is read (`codecs/psw.PVSMESH_SIZE`). The relation itself
        # is unchanged — it is still asset-level, because a mesh has no `Ref`
        # -- but a note that says "43 meshes" is a different quality of claim
        # from one that says the file mentions the index somewhere.
        users = collections.Counter()
        try:
            for slot in getattr(model, "mesh_materials")().values():
                users[slot] += 1
        except Exception:                                   # noqa: BLE001
            users = collections.Counter()
        out = []
        seen = set()
        for i in wanted:
            if not 0 <= i < len(materials):
                # The cross-file bound the codec could not check. An index past
                # the end is a real finding, not something to drop silently.
                out.append(Relation(
                    me, "textured_by", Ref("asset", "(material %d)" % i),
                    ORIGIN_CONTENT, provenance.UNK,
                    note="manMatIndices names material %d but %s holds only %d"
                         % (i, os.path.basename(static), len(materials)),
                    locator="PSWStreamPVS.manMatIndices"))
                continue
            tex = by_pointer.get(materials[i].texture)
            name = getattr(tex, "name", "") if tex else ""
            if not name or name in seen:
                continue
            seen.add(name)
            drawn = users.get(i, 0)
            out.append(Relation(
                me, "textured_by", Ref("asset", name), ORIGIN_CONTENT,
                provenance.OBS,
                note="PSWStreamPVS.manMatIndices -> %s material %d -> mpTexture"
                     "%s" % (os.path.basename(static), i,
                             ("; %s with it" % counted(
                                 drawn, "mesh draws", "meshes draw"))
                             if drawn else ""),
                locator="PSWStreamPVS.manMatIndices"))
        return out

    # -- what a model holds inside itself ------------------------------------
    def _own_rasters(self, ctx, me):
        """`BUS.PC1 contains asset:pbus` — a model that embeds its own skins.

        **The fourth instance, and the one that generalizes.** A Generation 0
        PS2 car stores its rasters *inside itself* — `BUS.PC1` holds `pbus` at
        256x512 and `dummy` at 16x16, both with pixels and CLUT — where a
        Generation 0 `.dff` stores only names. `_textures_held` covers the two
        shapes that state a texture without decoding one (`mpTexture` on a
        `.rcx`, `descriptors()` on a dictionary) and had no answer for a codec
        whose rasters arrive as `preview.IMAGE`.

        Gated on the model declaring `material_names`, which is what bounds the
        cost: this asks the codec to decode, and a texture dictionary holding
        2,342 rasters is exactly the 15.8-second mistake `_dictionary_names`
        exists to avoid. A dictionary declares no material names and never
        reaches here; a car declares eleven and costs 0.056 s.

        Only a label the model's **own materials name** is claimed. A codec
        that offers a raster nothing in the file uses is offering a picture,
        not a binding, and stating `contains` for it would put an unreachable
        name into the index.
        """
        model, codec = ctx.model, ctx.codec
        names = getattr(model, "material_names", None)
        if codec is None or not names or not isinstance(names, (list, tuple)):
            return ()
        wanted = set(n for n in names if n)
        if not wanted:
            return ()
        from ..core import preview as preview_mod
        try:
            tracks = codec.previews(model).get(preview_mod.IMAGE) or ()
        except Exception:                                       # noqa: BLE001
            return ()
        out, seen = [], set()
        for track in tracks:
            label = getattr(track, "label", "")
            if (label not in wanted or label in seen
                    or not getattr(track, "viewable", False)):
                continue
            seen.add(label)
            w = getattr(track, "width", 0) or 0
            h = getattr(track, "height", 0) or 0
            out.append(Relation(
                me, "contains", Ref("asset", label), ORIGIN_CONTENT,
                provenance.OBS,
                note="%dx%d, embedded in this model and named by its own "
                     "materials" % (w, h) if w and h else
                     "raster embedded in this model",
                locator="RwTexture/RwRaster"))
        return out

    # -- what a codec says it samples but does not own ------------------------
    def _declared_resources(self, ctx, me):
        """`asset:Data/Global.txd contains asset:UnbrokenGlass`, and the user.

        **The other half of `_own_rasters`, and the half that stops a shared
        resource looking like a lost one.** A codec that has traced where its
        surfaces get their pixels answers in `model.renderresource`'s shape --
        `LOCAL` for what is inside this file, `GLOBAL`/`SHARED` for what is in
        another one and named rather than embedded. `_own_rasters` covers the
        first; without the second, a Generation 2/3 car reported its glass and
        its underside `missing`, with *"nothing beside this asset holds a
        texture called 'UnbrokenGlass'"* — true of what is beside it, and a
        false impression, because the codec knows the name, the file and the
        function that resolves it.

        `listed` is the state that already means this and it is why no new
        vocabulary is coined: *something holds the name and its pixels did not
        decode here*. The holder is 8.5 MB and lives in a sibling subtree, so
        `SiblingContentRelations` will not read it and the pixels genuinely do
        not decode on this path — reporting the owner without the image is
        the honest answer rather than a downgrade.

        **Duck-typed on the codec offering `render_resources`, not on a
        format.** Any codec that traces its resources participates by existing,
        exactly as `_own_rasters` binds any codec whose rasters arrive as
        `preview.IMAGE`. Graded `SUP` and never `OBS`: nothing here opened the
        holder, and the claim rests on the codec's own cited evidence.
        """
        codec = ctx.codec
        produce = getattr(codec, "render_resources", None)
        if produce is None:
            produce = getattr(type(codec), "render_resources", None)
        module = getattr(type(codec), "__module__", "")
        if produce is None and module:
            import sys
            produce = getattr(sys.modules.get(module), "render_resources", None)
        if produce is None or ctx.model is None:
            return ()
        from ..model import renderresource as rr
        try:
            traced = produce(ctx.model)
        except Exception:                                       # noqa: BLE001
            return ()
        out = []
        for res in getattr(traced, "resources", ()) or ():
            name = getattr(res, "name", "")
            if not name:
                continue
            # Every resource this asset can sample is one it *uses*, whoever
            # owns it. Stating that separately from ownership is what lets a
            # surface list a car's glass at all.
            out.append(Relation(
                me, "textured_by", Ref("asset", name), ORIGIN_CLAIM,
                provenance.SUP, note=_resource_note(res),
                locator=getattr(res, "mechanism", None)))
            owner = getattr(res, "source", None)
            if not owner or getattr(res, "ownership", None) == rr.LOCAL:
                # LOCAL is `_own_rasters`' to state, from decoded pixels, and
                # two producers claiming one fact is how they come to disagree.
                continue
            out.append(Relation(
                Ref("asset", owner), "contains", Ref("asset", name),
                ORIGIN_CLAIM, provenance.SUP,
                note=_resource_note(res), locator=getattr(res, "source", None)))
        return out

    # -- what a Generation 0 world holds in its own arena ---------------------
    def _arena_textures(self, ctx, me):
        """`EU2.PSW contains asset:base10` — the streamed texture arena.

        **The third instance of one defect, and the earliest generation.** A
        Generation 0 world keeps its rasters in a 1.13 MB arena inside its own
        `.psw`, above the unit ring; `codecs.psw` decodes all 72 of `EU2`'s and
        offers them as `preview.IMAGE`, and the scene's 72 material names match
        those labels **72 of 72**. The Materials pane still reported every one
        `missing`, because resolution goes through the index and no producer
        stated that this file holds them.

        Generation 1 moved the rasters into the sibling `.pss`
        (`_world_textures`) and Generation 2/3 into the sibling `STATIC.DAT`
        (`_gen2_track_textures`). Three storage decisions, one relation --
        which is exactly why the pane needs no branch and this module has
        three small methods instead.

        Stated only for a raster that actually decoded, the discipline
        `_world_textures` applies: claiming a container holds pixels it could
        not read makes a binding read `bound` when the honest answer is
        `listed`.
        """
        from ..codecs.psw import require_world_operation
        require_world_operation(ctx.model, "texture-relations")
        arena = getattr(ctx.model, "world_textures", None)
        if not arena:
            return ()
        out = []
        for name, track in arena.items():
            if not name or not getattr(track, "viewable", False):
                continue
            w = getattr(track, "width", 0) or 0
            h = getattr(track, "height", 0) or 0
            out.append(Relation(
                me, "contains", Ref("asset", name), ORIGIN_CONTENT,
                provenance.OBS,
                note="%dx%d, decoded from this world's own texture arena"
                     % (w, h) if w and h else
                     "texture in this world's own arena",
                locator="CSpoolBuffer texture chunk"))
        return out

    # -- what a Generation 2/3 track holds and is painted with ---------------
    def _gen2_track_textures(self, ctx, me):
        """`STATIC.DAT contains asset:texture 0`, and the streamed half's join.

        **The Generation 2/3 counterpart of `_world_textures` and
        `_streamed_world_textures`, and the reason the Materials pane reported
        a Burnout 3, Revenge or Dominator track as entirely unpainted.**

        Nothing about that pane is title-specific — it renders whatever
        `resolve.material_bindings` returns, and that resolves a name by asking
        the index for something that `contains` it. Burnout 1/2 answered
        because the two methods above state the `.pss` side of the join;
        Generation 2/3 had no producer at all, so all 156 of one track's
        materials came back `missing` with *"nothing beside this asset holds a
        texture called 'texture 0'"* — while the `STATIC.DAT` one directory
        away held every one of them and `OpenAsset._name_gen2_materials` had
        already decoded 180 of them into the Image tab. **The file was
        answering a question nobody asked it**, which is the same sentence
        `_world_textures` carries for the same defect one generation earlier.

        Both halves are stated, because they are different claims:

            STATIC.DAT   contains     -- where the pixels are
            STREAMED.DAT textured_by  -- whose surfaces use them

        The streamed side is restricted to the materials the world's own units
        name through `CB4StreamedTrackPVS.man16MaterialIndices`, exactly as the
        Burnout 2 method restricts itself to `manMatIndices`. It costs a PVS
        walk and no geometry decode — 98 units in 0.07 s on the sample track.

        A track whose static half is absent or will not parse contributes
        nothing and says so through absence, like a model whose dictionary this
        build does not ship.
        """
        model = ctx.model
        if model is None:
            return ()
        from . import resolve as resolve_mod

        # **Duck-typed on what the model offers, never on the title.** The
        # static half is a `gen2track.Track` (it carries the blob its records
        # are relative to); the streamed half is a `StreamedFile` (it carries
        # the unit offset table). Nothing here reads a title, a platform or a
        # directory name.
        is_static = (hasattr(model, "static")
                     and callable(getattr(model, "textures", None))
                     and callable(getattr(model, "materials", None)))
        is_streamed = (hasattr(model, "offsets")
                       and callable(getattr(model, "unit", None))
                       and not is_static)
        if not (is_static or is_streamed):
            return ()

        static = ctx.path if is_static else resolve_mod.gen2_static_for(ctx.path)
        if not static:
            return ()
        used, held = resolve_mod.gen2_texture_names(static)
        if not held and not used:
            return ()

        out = []
        if is_static:
            for label in sorted(held, key=_texture_order):
                w, h, d = held[label]
                out.append(Relation(
                    me, "contains", Ref("asset", label), ORIGIN_CONTENT,
                    provenance.OBS,
                    note="%dx%d at %d bpp, embedded in this static track" % (w, h, d)
                         if w and h else "texture embedded in this static track",
                    locator="CB4StaticTrackData.mpapTextures"))
            # Held and used are different claims and a static track makes both,
            # exactly as a `.pss` does: its own materials name these rasters.
            for label in sorted(set(used.values()), key=_texture_order):
                out.append(Relation(
                    me, "textured_by", Ref("asset", label), ORIGIN_CONTENT,
                    provenance.OBS,
                    note="a CB4TrackMaterial in this track cycles this CGtTexture",
                    locator="CB4TrackMaterial.mpapTextures"))
            return out

        drawn = set()
        try:
            for i in range(len(model.offsets)):
                pvs = getattr(model.unit(i), "pvs", None)
                if pvs is None or not getattr(pvs, "usable", False):
                    continue
                drawn.update(pvs.materials())
        except Exception:                                       # noqa: BLE001
            return ()
        seen, holder = set(), os.path.basename(static)
        for index in sorted(drawn):
            label = used.get(index)
            if label is None or label in seen:
                continue
            seen.add(label)
            out.append(Relation(
                me, "textured_by", Ref("asset", label), ORIGIN_CONTENT,
                provenance.OBS,
                note="man16MaterialIndices -> %s material %d -> mpapTextures"
                     % (holder, index),
                locator="CB4StreamedTrackPVS.man16MaterialIndices"))
        return out

    # -- what a container holds ---------------------------------------------
    def _entries(self, ctx, me):
        """Filesystem entries, for a container that parsed one.

        The probe reads `model`, not the caller's wrapper. `core.content` was
        reading the wrapper, which is why a fully parsed ISO reported "this
        content is not a container".
        """
        model = ctx.model
        entries = getattr(model, "entries", None)
        if not entries:
            return ()
        out = []
        for e in entries:
            if getattr(e, "is_dir", False):
                continue
            path = getattr(e, "path", None) or str(e)
            out.append(Relation(
                me, "contains", Ref("asset", os.path.basename(path)),
                ORIGIN_CONTENT, provenance.OBS,
                note=path, locator="directory record"))
            if len(out) >= 4000:
                break
        return out


@register
class SiblingContentRelations(Producer):
    """The other end of a cross-file join.

    `KOJACK.DFF textured_by asset:kojak` and `GLOBAL.DIC contains asset:kojak`
    are two halves of one relationship, and an index built from a single open
    file holds only the half that file states. The join closes when both are
    present — so this producer reads the *siblings* through the ordinary codec
    path and lets them state their own half.

    Deliberately general: it names no format and asks no question about what a
    sibling is for. Any codec that emits `contains` or `textured_by` today
    participates, and any codec that starts emitting them tomorrow participates
    without this module changing — which is the property that had to hold.

    **Budgeted, because a track folder is not a frontend folder.** Siblings are
    taken smallest-first under a total byte budget, so a 12 KB texture
    dictionary is always read and a 40 MB streamed world never is. A sibling
    that shares the open file's name goes before them all: it is that file's
    other half and not a neighbor. Burnout 2's FWYL has 13 `.bgd` beside its
    world, which spent the budget before the `.pss`: the index then named the
    file that holds a texture for none of the track's 110, and names it for all
    of them this way (2026-12-23). The window's own pictures do not depend on it
    (`resolve._joined_tracks`). Whatever the
    budget excluded is reported by `skipped()` rather than silently dropped: a
    join that did not close because of a budget must not look like a join that
    does not exist.
    """

    name = "siblings"
    priority = 74

    #: Total bytes this producer will parse for one open file.
    BUDGET = 24 * 1024 * 1024
    #: Largest single sibling worth reading. Above this a file is content in
    #: its own right, not a lookup table for the file that is open.
    MAX_FILE = 8 * 1024 * 1024
    #: Predicates worth crossing a file boundary for. A sibling's structural
    #: relations are its own business; only the ones that *resolve a name* are
    #: wanted here.
    JOINING = ("contains", "textured_by", "sounded_by")

    #: What each neighbor was found to state, by address, size and time:
    #: `{key: None when no codec reads it, else (relations...)}`. A folder of
    #: 19 cars was decoded in full, models and pictures, for every one of them
    #: opened: 2.3 s each (2026-12-23). A `Relation` holds names, so the whole
    #: of a retail disc is a few megabytes here.
    KNOWN = collections.OrderedDict()
    KNOWN_MAX = 8192

    def __init__(self, ctx=None):
        Producer.__init__(self, ctx)
        self._skipped = []

    def available(self):
        return bool(self.ctx is not None and self.ctx.siblings)

    @staticmethod
    def _stamp(path, size):
        """What a neighbor is known under, or `None` when it cannot be."""
        host = path.split("!", 1)[0]
        try:
            return path, size, os.stat(host).st_mtime_ns
        except OSError:
            return None

    def _stated(self, path, size):
        """The joining relations the file at `path` states; `None` when it is
        unreadable or no codec reads it, which costs none of the budget."""
        key = self._stamp(path, size)
        if key is not None and key in self.KNOWN:
            return self.KNOWN[key]
        stated = self._read(path)
        if key is not None:
            self.KNOWN[key] = stated
            while len(self.KNOWN) > self.KNOWN_MAX:
                self.KNOWN.popitem(last=False)
        return stated

    def _read(self, path):
        from ..core import openable
        from ..codecs import base as codec_base
        got = openable.read(path)
        if got.problem or not got.blob:
            return None
        codec = codec_base.identify(path=path, blob=got.blob)
        if codec is None:
            return None
        try:
            model = codec.parse(got.blob, codec_base.Context(source=path))
        except Exception:                                       # noqa: BLE001
            return ()
        sub = ContentRelations(type(self.ctx)(path=path, blob=got.blob,
                                              model=model, codec=codec))
        return tuple(rel for rel in sub.relations()
                     if rel.predicate in self.JOINING)

    def relations(self):
        from ..core import openable
        out, spent = [], 0
        entries = []

        def stem(address):
            name = str(address or "").replace("\\", "/").rsplit("/", 1)[-1]
            return os.path.splitext(name)[0].casefold()
        own = stem(getattr(self.ctx, "path", ""))
        for name, path in self.ctx.siblings:
            try:
                if "!" in path:
                    # The storage Source declares the member size; filesystem
                    # stat cannot address a member and silently skipped it.
                    head = openable.read(path, limit=1)
                    if head.problem:
                        continue
                    size = head.size
                else:
                    size = os.path.getsize(path)
            except OSError:
                continue
            entries.append((size, name, path))
        entries.sort(key=lambda row: (stem(row[1]) != own, row))
        for size, name, path in entries:
            if size > self.MAX_FILE or spent + size > self.BUDGET:
                self._skipped.append((name, size))
                continue
            stated = self._stated(path, size)
            if stated is None:
                continue
            spent += size
            out.extend(stated)
        return _dedupe(out)

    def skipped(self):
        """`[(name, size)]` the budget excluded. Never silent."""
        return tuple(self._skipped)


def _walk(node):
    """Every chunk in a RenderWare tree, root first. Iterative; never recurses
    deeper than the file allows."""
    stack, seen = [node], 0
    while stack and seen < 20000:
        cur = stack.pop()
        seen += 1
        yield cur
        kids = getattr(cur, "children", None) or ()
        stack.extend(kids)


def _dedupe(rels):
    seen, out = set(), []
    for r in rels:
        if r.id in seen:
            continue
        seen.add(r.id)
        out.append(r)
    return out
