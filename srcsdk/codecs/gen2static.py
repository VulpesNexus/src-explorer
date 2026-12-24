"""
Generation 2 static track database — `STATIC.DAT`.

The resident half of the Generation 2 world subsystem, and the successor to
Burnout 2's `.pss`. It owns the tables every streaming unit indexes into --
materials, textures, instances, props — the whole-track collision KD-tree, and
the seek index into `STREAMED.DAT`.

**It holds no geometry**, which is why this codec offers no scene. Opening a
`STATIC.DAT` should tell a user what the track *contains*; opening its
`STREAMED.DAT` (`codecs.gen2streamed`) shows the geometry.

**`.dat` is a weak extension**, so the claim here is structural: a small version
word, a header size the file states about itself, and every pointer field
landing inside the file. Measured on 409 of 409 non-Xbox-360 files.

**Every platform reads since 2026-10-23.** The PSP (Legends v39, Dominator v48)
and Xbox 360 (Revenge v60) headers that were refused by size are solved against
the seek table (`model.gen2staticlayouts`), and their textures decode through
`model.gen23raster`; 1,857 of 1,857 held `STATIC.DAT` parse
(`tests.test_gen2platforms`).
"""

from ..core import locator as locator_mod
from ..core import outline as outline_mod
from ..core import preview, provenance
from ..core import spans as spans_mod
from ..model import gen2collision, gen2track, mesh as mesh_mod
from ..model import gen23raster, gen2staticlayouts
from .base import Checker, Codec, OutlineNode, register

#: Header sizes a symbol witness covers, plus v52's solved 100. See
#: `model.gen2track.Track._layout`.
KNOWN_HEADERS = (96, 100, 104)

#: Header sizes with no symbol witness, **read since 2026-10-23** through the
#: layouts `model.gen2staticlayouts` solved against the seek table (they were
#: refused by name until then). Kept as names for the outline.
SEEN_HEADERS = {136: "Revenge v60, Xbox 360",
                208: "Legends v39, PSP", 224: "Dominator v48, PSP"}

#: What one member spans inside the static image, per kind. Both are the
#: reader's own numbers rather than a guess at a struct's true length:
#:
#: `TEXTURE_RECORD` is the span `model.gen2track.Texture` reads and the span
#: `Track.textures` requires to exist before it will read one at all
#: (`p + 52 <= len(static)`). It is deliberately **not the whole raster**:
#: `cpPixels` and `palette` address the pixel array and the CLUT from the
#: record's own start, they lie elsewhere in the file, and *no field states a
#: record's total length* — so an extent that reached them would be inventing
#: a bound instead of reading one.
TEXTURE_RECORD = 52
#: `CB4TrackMaterial` — the 40-byte stride `Track.materials` walks.
MATERIAL_RECORD = 40


class Gen2StaticCodec(Codec):

    ext = ()
    weak_ext = (".dat",)
    name = "gen2static"
    #: This codec walks to the end of the file, so a window is not enough.
    needs_whole_file = True
    title = "Generation 2 static track database"
    concept = "track-world-visual"

    def sniff(self, blob):
        """Version, the self-declared header size, and plausible counts.

        `mpapTextures` at +24 is the first array after `CB4StaticTrackData`, so
        it *is* the header's size — the file states it. That plus a small
        version word and non-absurd table counts excludes every other `.dat`
        family measured: an `ENVIRO.DAT` leads with a float, a `PROPINST.DAT`
        with 2 or 3, and a `STREAMED.DAT`'s +24 is inside a bounding box.
        Measured over 1,642 corpus `.dat` files: **409 of 409 STATIC claimed,
        and 0 of 1,233 non-STATIC.**

        **Every field read here is in the first 96 bytes, deliberately.** The
        first version also required the material pointer to land inside `blob`,
        which is true of the file and false of a 2 MB identification window --
        so it claimed 205 of 409 and would have reported the rest as
        unrecognised. *A partial read may never decide a file's identity*, and
        a sniff that consults `len(blob)` has made itself length-dependent
        without saying so.
        """
        if blob is None or len(blob) < 96:
            return False
        try:
            data = blob
            if data[:1] == b"\x78":
                import zlib
                # A window is not a stream: an incomplete deflate is expected
                # here and is not evidence either way, so a partial inflate is
                # accepted when it reaches the header.
                try:
                    data = zlib.decompress(data)
                except zlib.error:
                    data = zlib.decompressobj().decompress(data, 4096)
                if len(data) < 96:
                    return False
            le = gen2track._u32(data, 0)
            be = gen2track._u32(data, 0, True)
            big = be < le and be < 4096
            ver = be if big else le
            if not 1 <= ver < 4096:
                return False
            hdr = gen2track._u32(data, 24, big)
            # **A header size and the version beside it, together.** A size
            # alone claimed Legends' `pveh/vlist.bin` (version 7, +24 = 136)
            # as an Xbox 360 track on all 8 copies the corpus holds; every
            # real `STATIC.DAT` states one of the pairs `KNOWN_PAIRS` lists
            # (measured 2026-10-23 over the 1,865 files this codec claimed:
            # 1,857 pair, the 8 `vlist.bin` do not).
            if not gen2staticlayouts.known_pair(hdr, ver):
                return False
            mats = gen2track._i16(data, 12, big)
            tex = gen2track._i16(data, 22, big)
            return 0 <= mats < 8192 and 0 <= tex < 8192 and (mats or tex)
        except Exception:                                      # noqa: BLE001
            return False

    def parse(self, blob, ctx=None):
        # `STREAMED.DAT` is a sibling and a codec may not read storage, so the
        # track is parsed with an empty streamed half. Everything this codec
        # shows — counts, tables, the seek index — lives in `STATIC.DAT`.
        return gen2track.load(blob, b"")

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "Static track database", kind=outline_mod.CONTAINER,
            grade=provenance.OBS,
            detail="version %d, %d-byte header%s"
                   % (obj.version, obj.header_size,
                      ", zlib (Xbox 360)" if obj.inflated else
                      (", big-endian" if obj.be else "")))
        layout = getattr(obj, "layout", None) or {}
        if "platform" in layout:
            root.add(OutlineNode(
                "Header layout (%s)" % SEEN_HEADERS.get(obj.header_size,
                                                        layout["platform"]),
                kind=outline_mod.RAW, grade=provenance.OBS,
                detail="solved, no symbol witness: mn16HullCount +%d, "
                       "mpaStreamSeekOffsets1P +%d, 2P +%d, mpKDTree %s; the "
                       "count reads a seek table whose units tile "
                       "STREAMED.DAT on every held file of this version "
                       "(model.gen2staticlayouts)"
                       % (layout["hulls"], layout["seek1p"], layout["seek2p"],
                          "+%d" % layout["kdtree"] if layout["kdtree"]
                          else "not read")))
        content = OutlineNode("Content", kind=outline_mod.RAW,
                              grade=provenance.OBS)
        # **What a track is made of, in Criterion's own words.** These counts
        # were already read and only four of them were shown; a user asking
        # "what is in this world?" was told materials, textures, instances and
        # units and nothing about the backdrops, chevrons, water or reflection
        # planes the same header declares.
        e = ">" if obj.be else "<"
        import struct as _s
        i16 = lambda o: _s.unpack_from(e + "h", obj.static, o)[0]
        for label, value, claim in (
                ("materials", obj.n_materials, "mn16NumMaterials"),
                ("textures", obj.n_textures, "mn16NumTextures"),
                ("placed instances", obj.n_instances, "mn16NumInstances"),
                ("backdrops", i16(28), "mn16NumBackdrops"),
                ("chevrons", i16(30), "mn16NumChevrons"),
                ("water planes", i16(32), "mn16NumWater"),
                ("reflection planes", i16(34), "mn16NumReflection"),
                ("streaming units", obj.hull_count, "mn16HullCount")):
            content.add(OutlineNode(
                "%s: %d" % (label, value), kind=outline_mod.RAW,
                grade=provenance.OBS, detail=claim))
        root.add(content)

        # **Materials, grouped by what they draw.** `meShaderID`'s low three
        # bits are `EB4TrackShader` — Criterion's own name for what a surface
        # is — so a material list can say "water" rather than "shader 6".
        mats = obj.materials()
        if mats:
            by_shader = {}
            for m in mats:
                by_shader.setdefault(m.shader_name, []).append(m)
            node = OutlineNode(
                "Materials", kind=outline_mod.RAW, grade=provenance.OBS,
                detail="%d CB4TrackMaterial records, %d distinct EB4TrackShader"
                       % (len(mats), len(by_shader)))
            for shader in sorted(by_shader):
                group = by_shader[shader]
                animated = sum(1 for m in group if m.animated)
                node.add(OutlineNode(
                    "%s: %d" % (shader, len(group)), kind=outline_mod.RAW,
                    grade=provenance.OBS,
                    detail="%s%s"
                           % ("%d cycle more than one texture; "
                              % animated if animated else "",
                              "materials %s"
                              % ", ".join(str(m.index) for m in group[:10]))))
            root.add(node)

        bound, total = obj.instances_bind()
        if total:
            node = OutlineNode(
                "Instance material binding", kind=outline_mod.RAW,
                grade=provenance.OBS if bound == total else provenance.UNK,
                detail="CB4StaticTrackInstance: %d of %d instances index a "
                       "material this track declares%s"
                       % (bound, total,
                          "" if bound == total else
                          " -- some records do not satisfy the instance laws"))
            # **The geometry each instance draws, now that it resolves.** T302
            # closed `CB4InstanceMesh`, and an outline that still described
            # only the material would be the same lag the node below this loop
            # had to be corrected for.
            geometry = {}
            try:
                for i, tm in obj.instance_meshes(0).items():
                    g = tm.build(">" if obj.be else "<")
                    geometry[i] = (len(g.vertices), len(g.triangles))
            except Exception:                                  # noqa: BLE001
                geometry = {}
            for inst in obj.instances()[:64]:
                material = obj.instance_material(inst)
                rasters = obj.material_rasters(material) if material else []
                got = geometry.get(inst.index)
                node.add(OutlineNode(
                    "instance %d" % inst.index, kind=outline_mod.RAW,
                    grade=provenance.OBS if material else provenance.UNK,
                    offset=inst.offset,
                    size=getattr(inst, "record_size", gen2track.INSTANCE_RECORD),
                    detail="%s; mn16MaterialUsed %d%s; LOD switch %.0f, stop "
                           "draw %.0f"
                           % ("%d vertices, %d triangles" % got if got
                              else "no render chunk resolves from mMesh",
                              inst.material,
                              " -> %s, %s" % (
                                  material.shader_name,
                                  ", ".join("%dx%d @%dbpp"
                                            % (r.width, r.height, r.depth)
                                            for r in rasters)
                                  or "no raster resolved")
                              if material else
                              " -- outside mn16NumMaterials (%d)"
                              % obj.n_materials,
                              inst.lod_switch, inst.stop_draw)))
            if total > 64:
                node.add(OutlineNode("... %d more" % (total - 64),
                                     kind=outline_mod.RAW, grade=provenance.UNK))
            root.add(node)

        # **The other four renderable arrays, T306/T308.** Until they were read
        # the outline could name their counts and nothing else, which is the
        # shape of a declaration nobody had followed: `CB4StaticTrackData`
        # declares five renderable arrays and this codec read one.
        try:
            resident = obj.resident_objects()
        except Exception:                                      # noqa: BLE001
            resident = []
        if resident:
            by_kind = {}
            for res in resident:
                by_kind.setdefault(res.kind, []).append(res)
            node = OutlineNode(
                "Resident objects", kind=outline_mod.RAW, grade=provenance.OBS,
                detail="CB4BackdropObject -> CB4StaticTrackObject: %d objects "
                       "in %d arrays, drawn in world space with no placement "
                       "transform" % (len(resident), len(by_kind)))
            mats = obj.materials()
            for kind in sorted(by_kind):
                group = by_kind[kind]
                built = tri = 0
                shaders = set()
                for res in group:
                    for tm, mi in obj.resident_meshes(res):
                        try:
                            g = tm.build(">" if obj.be else "<")
                        except Exception:                      # noqa: BLE001
                            continue
                        built += 1
                        tri += len(g.triangles)
                        if mi is not None and mi < len(mats):
                            shaders.add(mats[mi].shader_name)
                declared = sum(max(r.n_meshes, 0) for r in group)
                node.add(OutlineNode(
                    "%s: %d objects" % (kind, len(group)),
                    kind=outline_mod.RAW,
                    grade=provenance.OBS if built == declared
                    else provenance.UNK,
                    detail="%d of %d CB4TrackMesh decode, "
                           "%d triangles; %s"
                           % (built, declared, tri,
                              ", ".join(sorted(shaders)) or "no material "
                              "index resolves")))
            root.add(node)

        # **Props, the fifth renderable array.** The shapes are here; the
        # copies are in the sibling `PROPINST.DAT`, or in this file on Burnout
        # 3 and Legends, and `knowledge.resolve.gen2_track_props` joins them.
        # *Superseded, kept:* "geometry read, placement not … in the streamed
        # half that nothing has located" (T307).
        # Nor is any version refused now: Burnout 3's types are instance
        # records (`model.gen2b3props`), which one reader answers for.
        from ..model import gen2staticnative
        try:
            shapes = gen2staticnative.prop_shapes(obj)
        except Exception:                                      # noqa: BLE001
            shapes = {}
        if shapes:
            built = [s for s in shapes.values() if s.intact is not None]
            root.add(OutlineNode(
                "Prop geometry", kind=outline_mod.RAW,
                grade=(provenance.OBS if len(built) == len(shapes)
                       else provenance.UNK),
                detail="%d prop types, %d with an intact shape that decodes "
                       "(%d triangles), %d with a broken one, and %d pieces "
                       "of debris; the track's copies are placed by %s"
                       % (len(shapes), len(built),
                          sum(len(s.intact[0].triangles) for s in built),
                          sum(s.broken is not None for s in shapes.values()),
                          sum(len(s.pieces) for s in shapes.values()),
                          "this file"
                          if gen2staticnative.types_are_instances(obj)
                          else "PROPINST.DAT")))

        # **This node used to say NOT LOCATED and that went stale.** T263 was
        # answered the day after it was written — the binding exists and runs
        # material → mesh, which is the ordering a PS2 renderer wants — and
        # the outline kept telling users the opposite. A surface that describes
        # an older SDK than it ships with is the defect
        # `tests/test_frontend_truth` exists for; this is the same class, in a
        # codec rather than a panel.
        root.add(OutlineNode(
            "Streamed world material binding", kind=outline_mod.RAW,
            grade=provenance.OBS,
            detail="LOCATED. `CB4TrackMesh` carries no material index "
                   "and the join runs the other way: CB4StreamedTrackPVS's "
                   "man16MaterialIndices names the material and man8MeshIndex "
                   "names the mesh that draws it, per visible unit."))

        table = obj.seek_table()
        if table:
            node = OutlineNode(
                "Streaming index", kind=outline_mod.RAW,
                grade=provenance.OBS,
                detail="mpaStreamSeekOffsets1P: %d records, each naming a "
                       "high-detail unit and its LOD/collision unit in "
                       "STREAMED.DAT" % len(table))
            for r in table[:64]:
                node.add(OutlineNode(
                    "unit %d" % r.index, kind=outline_mod.RAW,
                    grade=provenance.OBS,
                    detail="high +%s (%s bytes), LOD +%s (%s bytes)%s"
                           % (format(r.high_offset, ","), format(r.high_size, ","),
                              format(r.lod_offset, ","), format(r.lod_size, ","),
                              "" if r.contiguous() else "   <== NOT CONTIGUOUS")))
            if len(table) > 64:
                node.add(OutlineNode("... %d more" % (len(table) - 64),
                                     kind=outline_mod.RAW, grade=provenance.UNK))
            root.add(node)
        if obj.seek_2p:
            root.add(OutlineNode(
                "Two-player streaming index", kind=outline_mod.RAW,
                grade=provenance.OBS,
                detail="mpaStreamSeekOffsets2P at +%d -- a second seek order "
                       "over one copy of the geometry" % obj.seek_2p))
        return root

    # ---- locator membership (§4) -------------------------------------------
    #
    # **What a `.DAT` member is, stated by the codec.** Before this the answer
    # was "nothing in any sense `openable.read` could honour": the outline's
    # eight children are rows such as `materials: 12` — a *description* of a
    # table, with no byte range and no key. Those rows are still not members
    # and never become ones by accident, which is why membership is declared
    # here rather than derived from the tree above.

    def members(self, obj, ctx=None):
        """Textures, materials and streaming units, by the file's own index.

        Three vocabularies, and each one's `opens` is a separate, honest
        answer:

        * `texture/<i>` — the `CGtTexture` at `mpapTextures[i]`. A byte range
          in this file, so it opens. What comes out is a raster header no codec
          claims, which §3.5 calls the correct result rather than a failure.
        * `material/<i>` — the 40-byte `CB4TrackMaterial` at
          `mpaMaterials + 40·i`. **Addressable and not openable** (§6 row 5):
          it carries its extent, so a surface can say exactly which bytes it
          is, and `opens=False` because it is part of its parent's structure
          rather than a payload of its own. P3 without P4, and the difference
          is meant to be visible.
        * `unit/<i>` — a `mpaStreamSeekOffsets1P` record. Its *payload* is in
          the sibling `STREAMED.DAT`, so it has no extent here and does not
          open: §8 Q3 leaves "may a member reach outside its parent?" to a
          decision, because answering it by implementing it would quietly retire
          the rule that a locator's bytes come from its host. The declared
          size is the unit's size in the sibling, so the refusal can say what
          it is refusing to hand over.

        Measured 2026-09-03 over every `STATIC.DAT` under
        `Reversing/Source Files` — 1,822 files, of which `sniff` claims 1,822
        and `parse` accepts **1,082** (the other 740 are the PSP and Xbox 360
        header sizes `Track._layout` refuses by name rather than guessing):
        **196,935 texture members and 201,273 material members enumerate with
        no exception, and every extent lands inside the static image, 0
        outside.** No parsed file has zero textures or zero materials, so the
        population could have shown the defect it does not show.
        """
        out = []
        for tex in obj.textures():
            out.append(locator_mod.Member(
                "texture/%d" % tex.index,
                label=self._texture_label(obj, tex),
                kind=outline_mod.TEXTURE, opens=True, size=TEXTURE_RECORD,
                extent=self._extent(obj, tex.offset, TEXTURE_RECORD), obj=tex))
        for mat in obj.materials():
            out.append(locator_mod.Member(
                "material/%d" % mat.index,
                label="material %d (%s)" % (mat.index, mat.shader_name),
                kind=outline_mod.RAW, opens=False, size=MATERIAL_RECORD,
                extent=self._extent(obj, mat.offset, MATERIAL_RECORD),
                obj=mat))
        for rec in obj.seek_table():
            out.append(locator_mod.Member(
                "unit/%d" % rec.index,
                label="streaming unit %d" % rec.index,
                kind=outline_mod.RAW, opens=False, size=rec.high_size,
                extent=None, obj=rec))
        return out

    @staticmethod
    def _extent(obj, offset, size):
        """`(offset, size)` inside the **file**, or None when there is no such
        range to promise.

        An Xbox 360 `STATIC.DAT` is a zlib stream and `gen2track.load` inflates
        it, so every offset this codec reads is an offset into the *inflated
        image* — which is not a range of the bytes a locator addresses. An
        extent is a promise about the parent's bytes; there is none to make
        here, so None is the answer and `member_source` below serves those
        bytes from the inflated image instead.
        """
        if obj.inflated:
            return None
        return (offset, size)

    def member_source(self, obj, source, member, ctx=None):
        """The default, except for an inflated Xbox 360 track.

        `core.locator.BytesSource` exists for members whose bytes are
        *computed*, and its worked example in the architecture document is
        precisely this one. `derived_from` names the Source the bytes came out
        of, so a chain that passed through a decompressor can still say what it
        read.

        **Measured 2026-09-03: 0 of the 1,082 parsed corpus `STATIC.DAT` are
        inflated**, so nothing in this corpus reaches the second branch. A
        corpus that cannot exhibit a fault cannot certify the handling of it
        either, which is why `tests/test_locator_stage2.py` authors a
        zlib-wrapped track rather than reporting a zero and calling it a pass.
        """
        if member is None:
            return None
        if obj is None or not obj.inflated:
            return Codec.member_source(self, obj, source, member, ctx)
        span = self._model_span(member)
        if span is None:
            return None
        offset, size = span
        return locator_mod.BytesSource(obj.static[offset:offset + size],
                                       derived_from=source)

    @staticmethod
    def _model_span(member):
        """`(offset, size)` inside the *static image* for a member that carries
        no extent, read back off the model object the member kept."""
        record = getattr(member, "obj", None)
        offset = getattr(record, "offset", None)
        if offset is None:
            return None
        return (offset, member.size or 0)

    def normalize_member_key(self, key):
        """`kind/index`, with the index compared as a number — so
        `texture/007` and `texture/7` are one address (§5.3). A key this
        vocabulary does not recognise is compared as written, because a stale
        locator must produce a refusal and not an exception."""
        text = str(key)
        kind, sep, index = text.partition("/")
        if not sep:
            return text
        try:
            return "%s/%d" % (kind, int(index.strip()))
        except ValueError:
            return text

    def collision(self, obj):
        """The track's collision world, or None.

        `model.gen2collision` owns the layout; this only locates the tree,
        which is `CB4StaticTrackData.mpKDTree` at a fixed offset in the header
        this codec already read.

        **A solved layout names the member, so nothing is searched there.**
        `gen2collision.find_tree` looks for the hull count in the first 128
        bytes, which the PSP layouts place past (+196, +200); `layout()`
        states `mpKDTree` instead — +104 on Xbox 360, and *not read* on PSP,
        whose word there addresses a record that is not this tree's shape.
        """
        layout = getattr(obj, "layout", None) or {}
        if "kdtree" in layout:
            at = layout["kdtree"]
            if at is None:
                return None
            ptr = gen2track._u32(obj.static, at, obj.be)
            if not ptr:
                return None
            try:
                return gen2collision.solve(obj.static, ">" if obj.be else "<",
                                           at=ptr)
            except gen2collision.CollisionError:
                return None
        try:
            return gen2collision.solve(obj.static, ">" if obj.be else "<",
                                       hull_count=obj.hull_count)
        except gen2collision.CollisionError:
            return None

    @staticmethod
    def _texture_label(obj, tex):
        """`texture N (WxH ...)` — from the platform's own record.

        A PS2 `CGtTexture` opens with an `RwRaster`, so width, height and
        depth are at +12/+16/+20; Xbox, Xbox 360 and PSP serialize their own
        native resource and `model.gen23raster` reads it. Before 2026-10-23
        an Xbox label printed the D3D format word as a width.

        **The PS2 label carries the record's own name since 2026-10-24**:
        `CGtTexture.macName[32]` at +0xA8 (`gen2track.ps2_texture_name`;
        printable and NUL-terminated on 150,587 of 150,587 held PS2 track
        textures; field from HeartWorthBreaking's digest, register S56). The
        superseded PS2 label, kept: ``"texture %d (%dx%d @%dbpp)"`` with no
        name, although every record states one.
        """
        try:
            r = gen23raster.raster(obj.static, tex.offset, obj.be)
        except gen23raster.RasterRefused:
            name = tex.ps2_name(obj.static)
            return "texture %d (%dx%d @%dbpp%s)" % (
                tex.index, tex.width, tex.height, tex.depth,
                ", " + name if name else "")
        return "texture %d (%dx%d %s%s)" % (
            tex.index, r.width, r.height, r.format_label,
            ", " + r.name if r.name else "")

    def scene(self, obj, ctx=None, catalogue=True):
        """The collision surface as triangles, and the prop types in rows.

        `catalogue` False leaves the rows out: the whole-track join asks for
        that, because a track shows its props where it places them.

        **This is the same thing `model.collision` gives a Burnout 2 world**,
        and it is the only geometry a `STATIC.DAT` holds — the render payload
        is in `STREAMED.DAT`. One mesh per 4,096 soups so a 3,546-soup track
        arrives as an object a user can select rather than as thousands.

        **And it says so on the mesh** (2026-10-24): `srcsdk.object_role` is
        `collision`, the word `codecs.gen2streamed` puts on the streamed half's
        collision layers and `semantics.explorer.classify.GEN2_TRACK_KINDS`
        names. Without it the 3D View called the whole surface `visible`. With
        it the surface is behind the *collision* switch, off by default like
        every other container's collision; the switch is one click away.
        """
        out = mesh_mod.Scene(name="collision")
        if catalogue:
            self.catalogue(obj, out)
        world = self.collision(obj)
        if world is None:
            return out
        from .gen2streamed import collision_mesh
        surface = collision_mesh(world, "collision")
        if surface is not None:
            index = out.add_mesh(surface)
            out.place(index, None, "collision",
                      mesh_extras={"srcsdk.object_role": "collision"})
        return out

    #: Meters between two shapes of a row, and between two rows.
    CATALOGUE_GAP = 1.0

    def catalogue(self, obj, out):
        """Every shape this file keeps to be copied, one row per type.

        A prop type's row is its intact shape, its broken one, and the debris
        it throws (`gen2staticnative.prop_shapes`); an instance's row is its
        near, far, and environment-map shapes. The track itself shows only the
        near and intact ones, and only of the types it places: 504 of the 885
        prop types of Revenge's retail PS2 tracks stand nowhere on their own
        track. **The rows are laid out here, not read**: the file gives these
        shapes no place, so each stands on y 0 beside the one before it, and
        the rows fill columns until the whole is about as wide as it is long.
        """
        from ..model import drawstate, gen2staticnative
        try:
            shapes = gen2staticnative.prop_shapes(obj)
        except Exception:                                      # noqa: BLE001
            shapes = {}
        rows = []
        for index in sorted(shapes):
            s = shapes[index]
            row = [s.intact, s.broken] + [p[:2] for p in s.pieces]
            rows.append(("prop-type", {"srcsdk.prop_type": index},
                         [r for r in row if r is not None]))
        by_index = {}
        for ins in obj.instances():
            by_index[ins.index] = (ins.material, ins.far_material,
                                   ins.env_material)
        near = {}
        for slot, word in enumerate(gen2track.StaticInstance.MESH_SLOTS):
            for index, tm in obj.instance_meshes(slot).items():
                try:
                    g = tm.build(">" if obj.be else "<")
                except Exception:                              # noqa: BLE001
                    continue
                g.name = "instance%d%s" % (index, "" if not slot
                                           else "/" + word)
                if g.vertices and g.triangles:
                    near.setdefault(index, []).append(
                        (g, by_index[index][slot]))
        rows += [("instance-type", {"srcsdk.instance_type": index}, near[index])
                 for index in sorted(near)]
        rows = [r for r in rows if r[2]]
        if not rows:
            return
        names, out.material_alpha = obj.material_labels()
        states = dict((m.index, drawstate.from_gen2(
            m, ps2=obj.native is None)) for m in obj.materials())
        sized, area = [], 0.0
        for role, extras, row in rows:
            boxes = [g.bounds() for g, _material in row]
            wide = sum(hi[0] - lo[0] + self.CATALOGUE_GAP for lo, hi in boxes)
            deep = max(hi[2] - lo[2] for lo, hi in boxes) + self.CATALOGUE_GAP
            sized.append((role, extras, row, boxes, wide, deep))
            area += wide * deep
        limit = max(area ** 0.5, max(s[5] for s in sized))
        left = z = column = 0.0
        for role, extras, row, boxes, wide, deep in sized:
            if z and z + deep > limit:
                left, z, column = left + column + self.CATALOGUE_GAP, 0.0, 0.0
            x = left
            for (g, material), (lo, hi) in zip(row, boxes):
                g.materials = [names.get(material, "material %d" % material)]
                g.draw_state = states.get(material)
                out.place(out.add_mesh(g),
                          (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
                          + (x - lo[0], -lo[1], z - lo[2]),
                          "%s[%s]" % (role, g.name), extras=dict(extras),
                          mesh_extras={"srcsdk.object_role": role})
                x += hi[0] - lo[0] + self.CATALOGUE_GAP
            z += deep
            column = max(column, wide)
        # What `knowledge.resolve.gen2_untextured` says of the whole track.
        out.material_states.update(
            ("material %d" % m.index, "untextured") for m in obj.materials()
            if not m.n_textures)

    def previews(self, obj, ctx=None):
        """The track's textures, and the scene (`scene`).

        **The scene is collision.** What it does hold is every raster the track
        draws with, and those decode with the pixel primitives the SDK has had
        since Burnout 2: `CGtTexture` opens with an `RwRaster` that is
        byte-identical to Generation 0's and Generation 1's.

        **Every platform, since 2026-10-23.** 11,245 of 11,245 PS2 rasters
        decode across Burnout 3, Revenge and Dominator through the PS2 path;
        Xbox (DXT behind the D3D texture resource), Xbox 360 (tiled Xenos)
        and PSP (GE swizzled, 8888 CLUT) each store a different native record,
        which `model.gen23raster` reads. *Superseded sentence, kept:* "PS2
        only, and the refusal is a fact about the platform … every Xbox raster
        refuses because Xbox stores DXT blocks behind a named header instead
        of an indexed `RwRaster`" — true of the reader then, never of the
        format.
        """
        tracks = []
        for t in obj.textures():
            # **Xbox, Xbox 360 and PSP, since 2026-10-23.** Each platform's
            # `CGtTexture` is its own native resource; `model.gen23raster`
            # recognises it from the record and decodes level 0. Measured
            # over every held file: 55,588 Xbox, 47,677 Xbox 360 and 61,263
            # PSP records are each recognised as their platform's record, and
            # no PS2 record is recognised as any of them.
            fam = gen23raster.family(obj.static, t.offset, obj.be)
            if fam is not None:
                try:
                    rgba, w, h, label, fam = gen23raster.rgba(
                        obj.static, t.offset, obj.be)
                except gen23raster.RasterRefused as exc:
                    tracks.append(preview.ImageTrack(
                        label="texture %d" % t.index, rgba=None,
                        note="not decoded: %s" % exc.message))
                    continue
                name = gen23raster.raster(obj.static, t.offset, obj.be).name
                tracks.append(preview.ImageTrack(
                    label="texture %d%s" % (t.index,
                                            " (%s)" % name if name else ""),
                    key="texture %d" % t.index, width=w, height=h, rgba=rgba,
                    note=gen23raster.note(fam, label)))
                continue
            rgba = None
            try:
                rgba = t.rgba(obj.static)
            except Exception:                                  # noqa: BLE001
                rgba = None
            if rgba is None:
                continue
            # **The PS2 record names itself** (`macName` at +0xA8, 150,587 of
            # 150,587 held PS2 track textures; HeartWorthBreaking's digest,
            # register S56), and the label is what an export names the file
            # after (`model.export.safe_name`), so the name rides in the same
            # `texture N (name)` form the native platforms already use. The
            # superseded PS2 label, kept: ``"texture %d" % t.index``.
            name = t.ps2_name(obj.static)
            tracks.append(preview.ImageTrack(
                label="texture %d%s" % (t.index,
                                        " (%s)" % name if name else ""),
                key="texture %d" % t.index,
                width=t.width, height=t.height,
                rgba=rgba,
                note="PS2 %d-bit indexed%s; pixels and CLUT located by the "
                     "raster's own pointers, relative to the CGtTexture. "
                     "Evidence claim gen2static.texture [OBS]."
                     % (t.depth, ", mipmapped" if t.mipmapped else "")))
        out = {}
        if tracks:
            out[preview.IMAGE] = tracks
        world = self.scene(obj)
        if world.meshes:
            out[preview.SCENE] = world
        return out

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        if obj.inflated:
            led.carry(0, len(blob), "gen2static/(zlib)")
            return led.seal()
        led.own(0, obj.header_size, "gen2static/header",
                claim="CB4StaticTrackData")
        if obj.seek_1p and obj.hull_count > 0:
            n = 16 * obj.hull_count
            if obj.seek_1p + n <= len(blob):
                led.own(obj.seek_1p, n, "gen2static/seek1p",
                        claim="mpaStreamSeekOffsets1P")
        if obj.seek_2p and obj.hull_count > 0:
            n = 16 * obj.hull_count
            if obj.seek_2p + n <= len(blob):
                led.own(obj.seek_2p, n, "gen2static/seek2p",
                        claim="mpaStreamSeekOffsets2P")
        # The three tables the material binding walks. `own` is right for all
        # three: each is read field by field *and* rebuildable from the model.
        # The instance array is claimed only where its record is the one this
        # reader knows — claiming 80-byte records in a file whose record is a
        # different size would put a wrong extent in the ledger, and the
        # overlap check is the instrument that would then be lying.
        bound, total = obj.instances_bind()
        # The record sizes are the platform's (`gen2staticnative.LAYOUTS`).
        native = obj.native.layout if obj.native is not None else None
        instance_record = (native.instance_record if native
                           else gen2track.INSTANCE_RECORD)
        object_record = (native.object_record if native
                         else gen2track.TRACK_OBJECT_RECORD)
        mesh_record = native.mesh_record if native else gen2track.MESH_RECORD
        payload = ("native mesh data" if native else "PS2 DMA render chunk")
        for base, size, path, claim in (
                (gen2track._u32(blob, 8, obj.be), 40 * obj.n_materials,
                 "gen2static/materials", "CB4TrackMaterial[]"),
                (gen2track._u32(blob, 24, obj.be), 4 * obj.n_textures,
                 "gen2static/texture-pointers", "mpapTextures"),
                (gen2track._u32(blob, obj.instance_fields[1], obj.be)
                 if total and bound == total
                 else 0, instance_record * obj.n_instances,
                 "gen2static/instances", "CB4StaticTrackInstance[]")):
            if base and size > 0 and base + size <= len(blob):
                led.own(base, size, path, claim=claim)
        # **The four resident renderable arrays and everything they address**
        # (T306/T308). Every extent here is stated by the file — a record
        # count, a fixed stride, `mn16NumMeshes`, or a DMA `ret` tag's own
        # `qwc` — so none of it is a guessed length. The ledger's overlap
        # check is the falsifier: three wrong claims in this project have been
        # caught by it on the day they were written, and a resident block whose
        # sub-arrays overlapped would mean a base is wrong.
        try:
            resident = obj.resident_objects()
        except Exception:                                      # noqa: BLE001
            resident = []
        for kind, coff, poff in gen2track.RESIDENT_ARRAYS:
            n = gen2track._i16(blob, coff, obj.be)
            base = gen2track._u32(blob, poff, obj.be)
            size = gen2track.BACKDROP_RECORD * max(n, 0)
            if base and size > 0 and base + size <= len(blob):
                led.own(base, size, "gen2static/%s-records" % kind,
                        claim="CB4BackdropObject[]")
        # The object arrays, one claim per `CB4BackdropObject`. Claimed only
        # where *every* object of that record read, because a partly-refused
        # array is one whose extent this reader cannot state — under-claiming
        # is safe and a wrong extent is what the overlap check exists to catch.
        by_owner = {}
        for res in resident:
            by_owner.setdefault((res.kind, res.owner), []).append(res)
        for (kind, owner), group in sorted(by_owner.items()):
            declared = gen2track._i16(blob, owner, obj.be)
            if len(group) != max(declared, 0):
                continue
            first = min(o.offset for o in group)
            size = object_record * len(group)
            if first + size <= len(blob):
                led.own(first, size, "gen2static/%s-objects" % kind,
                        claim="CB4StaticTrackObject[]")
        for res in resident:
            mats = res.material_array(blob)
            if mats is not None and max(res.n_meshes, 0) > 0:
                led.own(mats, 2 * res.n_meshes,
                        "gen2static/%s-materials" % res.kind,
                        claim="mpan16MaterialsUsed")
            meshes = obj.resident_meshes(res)
            if meshes:
                size = mesh_record * max(res.n_meshes, 0)
                if res.mesh_array + size <= len(blob):
                    led.own(res.mesh_array, size,
                            "gen2static/%s-meshes" % res.kind,
                            claim="CB4TrackMesh[]")
            for tm, _mi in meshes:
                for off, n in tm.chunks:
                    led.own(off, n, "gen2static/%s-payload" % res.kind,
                            claim=payload)
        # Prop geometry (T307): the record array, and what each prop's near
        # intact shape, near broken shape, and debris address. *Superseded,
        # kept:* "`mpaMesh2` is deliberately unclaimed, because its length is
        # unknown"; it is a near and a far pair. The far pairs stay unclaimed.
        try:
            props = obj.prop_geometry()
        except Exception:                                      # noqa: BLE001
            props = []
        if props:
            # The first record is the array's own start on every platform.
            base = props[0].offset
            size = getattr(props[0], "record_size",
                           gen2track.PROP_GEOMETRY_RECORD) * len(props)
            if base and base + size <= len(blob):
                led.own(base, size, "gen2static/prop-geometry",
                        claim="CB4StaticPropGeometry[]")
            # Types share payloads, so a chunk is claimed once.
            claimed = set()
            for p in props:
                pieces = [tm for tm, _pivot in obj.prop_pieces(p)]
                for tm, path in [
                        (obj.prop_mesh(p), "prop-payload"),
                        (obj.prop_mesh(p, broken=True), "prop-broken-payload")
                        ] + [(tm, "prop-debris-payload") for tm in pieces]:
                    for chunk in tm.chunks if tm is not None else ():
                        if chunk not in claimed:
                            claimed.add(chunk)
                            led.own(chunk[0], chunk[1], "gen2static/" + path,
                                    claim=payload)
        return led.seal(reason=spans_mod.NOT_MODELLED,
                        owner="gen2static/(unmodelled)")

    def validate(self, obj, ctx=None):
        """`Checker` is assert-style: `warn(cond, code, message)` fires when
        `cond` is false, and `validate` returns `c.done()`, not the checker.

        The first version had both wrong and only the failure branches were
        affected, so a clean sample file hid it and every Generation 2 file
        raised in the Explorer instead.
        """
        c = Checker(self.name)
        table = obj.seek_table()
        c.warn(bool(table), "NO_SEEK_TABLE",
               "no streaming index; this track's STREAMED.DAT cannot be "
               "indexed from here")
        world = self.collision(obj)
        layout = getattr(obj, "layout", None) or {}
        if world is None and "prop_lists" in layout:
            # **Burnout 3's header has no `mpKDTree`** (`gen2track.Track.
            # _layout`, 2026-10-24): +80 is the per-unit prop placement lists,
            # and its collision is per streaming unit. *Superseded, kept:*
            # this file used to note NO_COLLISION_TREE, "mpKDTree does not
            # resolve", on all 473 held Burnout 3 files.
            c.note("NO_WHOLE_TRACK_TREE",
                   "Burnout 3's static header carries no whole-track "
                   "collision tree (its +%d is the per-unit prop placement "
                   "lists); collision is per streaming unit, in STREAMED.DAT"
                   % layout["prop_lists"],
                   claim="gen2units.collision")
        elif world is None and "kdtree" in layout and layout["kdtree"] is None:
            c.note("COLLISION_TREE_NOT_READ",
                   ("this PSP layout's mpKDTree word is at +%d and the record "
                    "it addresses is not the CGtCollisionKDTree shape this "
                    "reader knows (zero box, absolute offsets), so the "
                    "resident collision is located and not read"
                    % layout["kd_located"]) if layout.get("kd_located") else
                   "this PSP layout's mpKDTree word is not identified (the "
                   "word before the hull count is 0 on every file of this "
                   "version), so no resident collision is read",
                   claim="gen2staticlayouts.psp")
        elif world is None:
            c.note("NO_COLLISION_TREE",
                   "CB4StaticTrackData.mpKDTree does not resolve to a "
                   "CGtCollisionKDTree this codec can read",
                   claim="gen2collision.tree")
        else:
            verts, tris, _tags = world.triangles()
            lo, hi = world.minimum, world.maximum
            slack = 40.0
            outside = sum(1 for v in verts
                          if not all(lo[i] - slack <= v[i] <= hi[i] + slack
                                     for i in range(3)))
            c.count("collision_polygons", len(tris))
            c.count("collision_vertices", len(verts))
            # **The tree states its own bounding box, so a wrong
            # dequantization cannot hide.** A vertex outside it is either a
            # decode error or a soup this reader placed wrongly, and either
            # way it is ours.
            c.warn(outside <= len(verts) // 50, "COLLISION_OUTSIDE_TREE_BOX",
                   "%d of %d collision vertices fall outside the KD tree's "
                   "own mBBox" % (outside, len(verts)),
                   claim="gen2collision.quantisation")
            c.note("COLLISION",
                   "%d soups, %d polygons, %d vertices"
                   % (world.n_soups, len(tris), len(verts)),
                   claim="gen2collision.tree")
        bad = [r.index for r in table if not r.contiguous()]
        if gen2staticlayouts.contiguity_measured(obj.header_size, obj.version):
            c.error(not bad, "SEEK_CONTIGUITY",
                    "records %s break lodOffset == highOffset + highSize, a "
                    "law that holds on 7,674 of 7,674 records over six "
                    "versions and three titles" % (bad[:8],))
        elif table:
            # **Not a relaxed law: a law that was never PSP's.** The PS2/Xbox
            # contiguity rule was measured on PS2 and Xbox; on PSP every
            # record still names two real units of its own hull (463 of 463
            # non-empty files, the hull-id law in `gen2staticlayouts`) and
            # they are stored in another order. SEEK_TILING below is the law
            # that holds on every platform, and it is an error here too.
            c.note("SEEK_ORDER_PSP",
                   "%d of %d records do not place the LOD unit right after "
                   "the high-detail one; PSP orders its units differently "
                   "(Legends stores LOD first), which is measured, not a "
                   "defect" % (len(bad), len(table)),
                   claim="gen2staticlayouts.psp")
        tiles, why = gen2staticlayouts.seek_tiling(table)
        c.error(tiles, "SEEK_TILING",
                "the seek records' 2 x %d units do not tile STREAMED.DAT "
                "exactly (%s). They do on every one of the 1,857 STATIC.DAT "
                "this codec claims, on every platform" % (len(table), why))
        c.error(not table or len(table) == obj.hull_count, "SEEK_COUNT",
                "%d seek records against mn16HullCount %d"
                % (len(table), obj.hull_count))

        bound, total = obj.instances_bind()
        # **A partial bind is the finding; a total miss is a known platform.**
        # Every PS2 file in the corpus binds all of its instances (27,751 of
        # 27,751) and every Xbox file binds roughly half by coincidence, so a
        # file in between is neither, and that is worth a warning. Zero is
        # reported as the Xbox record rather than as a fault, because it is one.
        c.warn(not total or bound == total or bound == 0,
               "INSTANCE_BINDING_PARTIAL",
               "%d of %d instances index a material this track declares. On "
               "PS2 this is total/total on every file measured; a partial "
               "result is neither the PS2 record nor the Xbox one and means "
               "the stride or the count is being read wrongly here."
               % (bound, total))

        unresolved = 0
        for inst in obj.instances():
            material = obj.instance_material(inst)
            if material is not None and not obj.material_textures(material):
                unresolved += 1
        c.warn(not unresolved, "MATERIAL_NAMES_NO_TEXTURE",
               "%d instances bind a material whose mpapTextures resolves to no "
               "CGtTexture. Both hops are relative to the material's own "
               "record and the second is signed; a reader that takes either "
               "for a file offset resolves 1 of 166 rather than 166 of 166."
               % unresolved)
        return c.done()

    def summary(self, obj, ctx=None):
        return ("Generation 2 static track v%d: %d streaming units, "
                "%d textures, %d materials, %d instances"
                % (obj.version, obj.hull_count, obj.n_textures,
                   obj.n_materials, obj.n_instances))


register(Gen2StaticCodec)


def register_texture_provider():
    """Claim Generation 2/3 `STATIC.DAT` in `model.texturecapability`.

    **Keyed on this codec, not on `.dat`.** Many formats carry `.dat`, so the
    provider names the reader that identified the bytes
    (`texturecapability.Provider.codecs`) and the registry asks
    `codecs.base.identify` when no extension answers. Every platform this
    codec reads is claimed; the survey (`model.mipchain.static_survey`)
    offers the PS2 track textures, with their mip chains, and refuses an Xbox,
    Xbox 360 or PSP file with a sentence naming the platform. Added
    2026-10-24: until then nothing wrote a track texture back at all.
    """
    from ..model import mipchain
    from ..model import texturecapability as tc
    return tc.register(tc.surveyed_provider(
        "track", (Gen2StaticCodec.name,), mipchain.static_survey,
        "srcsdk.model.mipchain"))
