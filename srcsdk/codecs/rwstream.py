"""
srcsdk.codecs.rwstream — the RenderWare stream codec (.rws, .dff).

The SDK's first fully vertical codec: parse → object model → validate →
serialize → byte-exact round-trip, proven on the project's real corpus of 426
files across three platforms (srcsdk/tests/test_rwstream.py).

It is deliberately a *structural* codec. It models the chunk tree exactly and
carries every leaf payload verbatim; it does not pretend to understand the
interior of a geometry or an audio block. That is the honest boundary today, and
it is already a working editor substrate — a caller can retarget a stream's
RenderWare version, lift or replace a texture dictionary, splice an atomic, or
diff two builds' trees, with a guarantee that untouched bytes stay untouched.

Semantic decoders (Clump → frames/geometry/materials) layer on top of this tree
later. When they arrive they will not need to re-learn the container format, and
they cannot regress it: the tree round-trip test stands underneath them.

Coverage is reported, not glossed. validate() records how many bytes sit in
leaves the SDK does not model, so `modelled_fraction` is a number the project
can watch go up instead of a claim anyone has to trust.

Stdlib-only.
"""
import collections
import struct

from . import rwaudio, rwgeometry, rwtexture, xadpcm
from .base import Codec, Context, register
from ..bin import rwchunk
from ..bin.binio import BinaryError, IncompleteFile
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker
from ..core.counts import counted


class RwStream(object):
    """Domain model: the ordered top-level chunks of one RenderWare file.

    Most files hold a single root (a CLUMP for .dff, a vendor-8 block for .rws)
    but .dff legitimately carry a trailing empty EXTENSION, so the model is a
    list rather than a single node.
    """

    def __init__(self, chunks, endian=rwchunk.LE, tail=()):
        self.chunks = list(chunks)
        self.endian = endian
        #: `[(offset, bytes, absorbed)]` for the run after the last chunk.
        #:
        #: Two different things, kept apart. `bytes` is trailing data nothing
        #: claims — **carried, not discarded**, so `build()` puts it back and a
        #: byte the codec drops is never a byte the round-trip cannot
        #: reproduce. `absorbed` is non-zero when those bytes turned out to
        #: belong to the last chunk after all, because its declared size was
        #: understated; they are then inside the tree and must **not** be
        #: appended again.
        self.tail = list(tail)
        #: `(bytes the header counts, bytes held)` of a cut file, or None.
        self.cut_short = None

    @property
    def absorbed(self):
        """Bytes recovered from an understated container size, 0 if none."""
        return sum(a for _o, _r, a in self.tail)

    # ---- shape ----
    @property
    def root(self):
        return self.chunks[0] if self.chunks else None

    def walk(self):
        for c in self.chunks:
            for item in c.walk():
                yield item

    def find(self, type_id):
        for c in self.chunks:
            hit = c.find(type_id)
            if hit is not None:
                return hit
        return None

    def find_all(self, type_id):
        out = []
        for c in self.chunks:
            out.extend(c.find_all(type_id))
        return out

    @property
    def version(self):
        """The library id of the first root chunk — a file-level property."""
        return self.chunks[0].version if self.chunks else 0

    def retarget(self, library_id):
        """Rewrite every chunk's library id. The simplest real edit this codec
        enables, and the one whose correctness the round-trip test pins."""
        for node, _ in self.walk():
            node.version = library_id
        return self

    def node_count(self):
        return sum(1 for _ in self.walk())

    def id_histogram(self):
        return collections.Counter(n.type_id for n, _ in self.walk())

    # ---- coverage ----
    def byte_coverage(self):
        """(modeled, unmodelled) bytes. Headers and container structure are
        modeled; leaf payloads are not (until a semantic codec claims them)."""
        modelled = unmodelled = 0
        for node, _ in self.walk():
            modelled += rwchunk.HEADER_SIZE
            if node.is_container:
                continue
            unmodelled += len(node.payload or b"")
        return modelled, unmodelled

    def total_size(self):
        return sum(c.total_size for c in self.chunks)

    # ---- structural equality for the round-trip harness ----
    def _asdict(self):
        return {"chunks": [c._asdict() for c in self.chunks],
                "endian": self.endian,
                "tail": [(o, r.hex(), a) for o, r, a in self.tail]}

    def __eq__(self, other):
        return (isinstance(other, RwStream) and self.chunks == other.chunks
                and self.endian == other.endian and self.tail == other.tail)

    def __ne__(self, other):
        return not self.__eq__(other)

    def __repr__(self):
        m, u = self.byte_coverage()
        return "RwStream(%d roots, %d nodes, %d B, %s)" % (
            len(self.chunks), self.node_count(), m + u,
            rwchunk.version_string(self.version))

    def tree(self, **kw):
        return "\n".join(c.tree(**kw) for c in self.chunks)


@register
class RwStreamCodec(Codec):
    name = "rwstream"
    # `.txd` was here until 2026-07-29 and is **deliberately gone.**
    #
    # It is RenderWare's conventional texture-dictionary extension, so claiming
    # it looked obviously right. The corpus disagrees: all 25 Burnout 3-era
    # `.txd` files open with the 8-byte magic `00 00 3C 54 81 ED DE BC` (or its
    # reverse on Xbox 360), and neither half of that is a legal RenderWare chunk
    # id — read as one it declares a vendor of 5,520,384 and a payload of 3 GB.
    # So this codec was claiming 25 files it cannot read, and declining them was
    # the *only* thing in the whole 8,362-file corpus that counted as a codec
    # defect rather than an absent format.
    #
    # Criterion reused a conventional extension for a format of their own. The
    # honest response is to stop claiming it: `core.formats` names `.txd` and
    # `UNKNOWN_RESEARCH_REGISTER.md` records what is known about it.
    ext = (".rws", ".dff")
    platform = "any"
    schema = None                       # no DWARF struct: this is a file format
    # Container claims, plus the semantic geometry layer's. They live in one
    # ledger because a user asking "how well is my .dff understood?" wants a
    # single answer, not one per module.
    claims = rwchunk.CLAIMS + rwgeometry.CLAIMS + rwaudio.CLAIMS
    round_trip_proven = True            # srcsdk/tests/test_rwstream.py, 426 files
    # **The root chunk declares the file's length, so a window is never
    # enough for a stream larger than the window.** `core.openable.read` caps
    # at 64 MiB and 12 corpus `.rws` exceed it — `trk03mgdd.rws` is 224.7 MB
    # -- so the Explorer refused every one of them with *"not a RenderWare
    # stream: chunk RWA_MUSICBANK declares 196,052,980 bytes, 67,108,852
    # remain"*: a statement about our read window wearing the clothes of a
    # statement about Criterion's file. Same defect `psw` had with `USAM.PSW`,
    # in the format holding 98.43% of the corpus's audio.
    #
    # Declaring this costs nothing on the other 1,754: `OpenAsset` re-reads
    # only when the codec asks **and the first read was actually short**.
    needs_whole_file = True

    # ---- identification ----
    def sniff(self, blob):
        """Content check: a plausible chunk header that tiles this exact file.

        Heuristic, and treated as the weakest evidence in the identification
        model — `identify()` will not let it override the format catalog.

        Three conditions matter and each was once missing. A declared `size` of
        0 fits every file, so it must be rejected outright; a real stream's root
        chunk covers the whole file, so requiring the header plus size to *reach
        the end* rather than merely fit inside is nearly free and throws out most
        coincidences; and **the chunk type must name a possible vendor.**

        That third one is Known Issue 5 for the fourth time, and this is the case
        that forced it. Burnout Legends on Nintendo DS uses a container whose
        magic is `0x87654321`, followed by a size that lands **exactly** on the
        end of the file and a third word that decodes as a plausible RenderWare
        3.x version. Two of the three tests passed on real data by coincidence, so
        `car.ttx` and `l2.nob` were identified as RenderWare streams and reported
        as *byte-exact round trips* — a false claim, in the audit, about 168
        files.

        The vendor field is what settles it. A chunk id is
        `MAKECHUNKID(vendor, id)`, so the vendor occupies bits 8..31, and
        `RwPluginVendor` in first-party `batype.h` **ends at 9** — Burnout's own
        private ids (`0x0163`, `0x0165`) are vendor 1. `0x87654321` claims vendor
        `0x876543`, which no RenderWare build has ever allocated. This is a fact
        about the format, from Criterion's own header, rather than another
        threshold.

        **The extent test is over the top-level RUN, not the root chunk**, and
        the earlier version of this method said "a real stream's root chunk
        covers the whole file" — which this module's own class docstring
        already contradicted two screens above, noting that `.dff`
        "legitimately carry a trailing empty EXTENSION". Measured: **154 of 154
        Burnout 1 Xbox `.dff` fail the single-root test**, because Criterion's
        exporter writes a `CLUMP` size 12 bytes short per atomic (see
        `rwchunk._resynchronise`), so the atomics and the trailing extension
        sit outside the root's declared extent. `identify()` still named them,
        because the format catalog outranks a sniff — but
        `model.scenesource` asks `sniff()` directly, so every one of those
        cars reported *"the rwstream codec does not claim this file"* and no
        Generation 0 model could be exported.

        Widening the extent does **not** weaken the Nintendo DS defense: that
        container is rejected on its vendor field, which is checked per chunk
        here and comes from Criterion's own `batype.h` rather than from a
        threshold.
        """
        if len(blob) < rwchunk.HEADER_SIZE:
            return False
        t, sz, ver = struct.unpack_from("<III", blob, 0)
        if t == 0 or sz == 0 or not rwchunk.plausible_version(ver):
            return False
        if rwchunk.GETVENDORID(t) > rwchunk.VENDOR_MAX:
            return False
        if rwchunk.HEADER_SIZE + sz == len(blob):
            return True
        # **Ask the extent helper, do not re-walk here.** Walking top-level
        # chunks by their declared sizes is precisely what the writer defect
        # breaks — the root's size is the wrong number, so the second header
        # lands mid-chunk and every plausibility test then fails on garbage.
        # `rwchunk.child_extent` is the one owner of "where does a run of
        # same-version chunks actually end", and `parse` already resynchronizes
        # through it; a second copy here would be the two-owners defect
        # `sdkaudit` exists to catch.
        return rwchunk.child_extent(blob, rwchunk.HEADER_SIZE, ver) == len(blob)

    # ---- parse ----
    def parse(self, blob, ctx=None):
        # Endianness here is a property of the *format*, not of the target
        # platform: RenderWare binary streams are little-endian everywhere.
        # [OBS] the GameCube dump's .rws/.dff — a big-endian PowerPC target --
        # parse as little-endian and fail as big-endian. So this codec ignores
        # ctx.endian, which is exactly the sort of thing Context exists to make
        # a deliberate, documented choice rather than an accident.
        # A remainder shorter than a 12-byte header cannot be a chunk, so it is
        # collected and reported rather than failing the file. 67 of 764
        # Burnout 2 `.rws` end with four such bytes (one with eight), and
        # refusing them cost every one of those files its audio, its outline
        # and its validation report — see `rwchunk.parse_stream`.
        if len(blob) >= rwchunk.HEADER_SIZE:
            root_type, declared, version = struct.unpack_from("<III", blob, 0)
            required = rwchunk.HEADER_SIZE + declared
            if (root_type and rwchunk.GETVENDORID(root_type) <= rwchunk.VENDOR_MAX
                    and rwchunk.plausible_version(version) and required > len(blob)):
                # One held file is: `audio/credits.rws` of the Burnout 2 Xbox
                # prototype of March 28, 2003, in the disc image as well. Its
                # 14,301,184 bytes are the first 97% of `music/creditsst.rws`
                # on the same disc, which is whole. It plays up to there.
                stream = self._cut(blob)
                if stream is not None:
                    stream.cut_short = required, len(blob)
                    return stream
                raise IncompleteFile(
                    "RenderWare root declares %d bytes, but this file has %d "
                    "(%d bytes missing); the stream is truncated"
                    % (required, len(blob), required - len(blob)),
                    4, "rwstream/root/size", stated=required, held=len(blob))
        tail = []
        try:
            chunks = rwchunk.parse_stream(blob, endian=rwchunk.LE, tail=tail)
        except BinaryError as e:
            raise ValueError("not a RenderWare stream: %s" % e)
        return RwStream(chunks, rwchunk.LE, tail)

    @staticmethod
    def _cut(blob):
        """The `RwStream` of a cut file with a sound in what is left, or
        None. A cut model or dictionary stays refused."""
        try:
            chunks, tail = rwchunk.parse_cut(blob, rwchunk.LE)
        except (BinaryError, struct.error):
            return None
        stream = RwStream(chunks, rwchunk.LE, tail)
        found = any(b.waves for b in rwaudio.banks_in(stream)) or any(
            b.decodable and b.payload for b in rwaudio.music_banks_in(stream))
        return stream if found else None

    # ---- validate ----
    def validate(self, obj, ctx=None):
        c = Checker("rwstream")
        c.error(obj.cut_short is None, "CUT_SHORT",
                "the header counts %d bytes and the file holds %d"
                % (obj.cut_short or (0, 0)), "rw.header")
        c.error(bool(obj.chunks), "EMPTY", "stream has no chunks", "rw.header")
        # Reported, never silent, and the two cases are not the same finding.
        for off, raw, absorbed in obj.tail:
            if absorbed:
                c.warn(False, "SIZE_UNDERSTATED",
                       "%s declares %d bytes fewer than its children occupy; "
                       "the missing %d were at +0x%X and are inside the tree. "
                       "A writer defect, not a reader tolerance -- the "
                       "children tile exactly at the larger extent"
                       % (obj.chunks[-1].name if obj.chunks else "the last "
                          "chunk", absorbed, absorbed, off),
                       claim="rw.header")
            elif raw:
                c.warn(False, "TRAILING_BYTES",
                       "%s after the last chunk at +0x%X (%s) -- "
                       "shorter than a 12-byte header, so not a chunk. "
                       "Carried verbatim" % (counted(len(raw), "byte"), off,
                                             raw.hex()),
                       claim="rw.header")

        versions = set()
        inferred = 0
        for node, depth in obj.walk():
            where = "0x%04X %s" % (node.type_id, node.name)
            versions.add(node.version)

            c.error(node.type_id != 0, "NULL_ID",
                    "chunk type 0 (NAOBJECT) is not a stream chunk",
                    "rw.ids", where)
            c.warn(rwchunk.plausible_version(node.version), "ODD_VERSION",
                   "library id 0x%08X is not RenderWare 3.x" % node.version,
                   "rw.version", where)

            if node.is_container:
                # A container's declared size must equal the sum of its
                # children; the size property recomputes it, so a mismatch here
                # would mean the tree cannot re-serialize to the same length.
                kids = node.missing + sum(
                    rwchunk.HEADER_SIZE + k.size for k in node.children)
                c.error(node.size == kids, "SIZE_MISMATCH",
                        "container size %d != children %d" % (node.size, kids),
                        "rw.header", where)
                if node.inferred_container:
                    inferred += 1
            else:
                c.error(node.payload is not None, "NO_PAYLOAD",
                        "leaf carries no payload", "rw.header", where)
                if node.type_id in rwchunk.CONTAINER_IDS and node.size:
                    # Documented container that refused to tile — either our id
                    # table is wrong for this build or the file is unusual.
                    c.warn(False, "OPAQUE_CONTAINER",
                           "%s is documented as a container but its %d bytes do "
                           "not tile into chunks" % (node.name, node.size),
                           "rw.ids", where)

        c.warn(len(versions) <= 1, "MIXED_VERSIONS",
               "stream mixes %d library ids: %s" % (
                   len(versions),
                   ", ".join(sorted("0x%08X" % v for v in versions))),
               "rw.version")

        modelled, unmodelled = obj.byte_coverage()

        # Semantic layer: wave banks. Their bytes stop being "preserved but not
        # understood" the moment rwaudio decodes them, so the coverage number
        # moves for the right reason rather than by redefinition.
        banks = rwaudio.banks_in(obj)
        audio_bytes = 0
        for b in banks:
            audio_bytes += (b.dict_size - rwchunk.HEADER_SIZE
                            - (b.unmodelled_bytes or 0))
            for w in b.waves:
                audio_bytes += w.record_size + len(w.data or b"")
        audio_bytes = min(audio_bytes, unmodelled)
        if banks:
            rwaudio.validate_banks(banks, c)

        c.count("nodes", obj.node_count())
        c.count("containers_inferred", inferred)
        c.count("bytes_total", modelled + unmodelled)
        c.count("bytes_structural", modelled)
        c.count("bytes_semantic", audio_bytes)
        c.unmodelled(unmodelled - audio_bytes, "RenderWare leaf payloads")
        if inferred:
            c.note("INFERRED_NESTING",
                   "%s split by heuristic, not by a documented id"
                   % counted(inferred, "container"), "rw.nesting.inferred")
        rep = c.done()
        # Geometry findings belong in this codec's report, not in a second
        # report the GUI knew to ask for. A user asking "is my .dff sound?"
        # wants one answer (SDK_SPEC 8.2).
        scene = self.scene(obj)
        if scene is not None and scene.meshes:
            rep.extend(rwgeometry.validate_scene(scene))
        return rep

    def scene(self, obj):
        """The stream's geometry as a `model.mesh.Scene`, or None."""
        try:
            return rwgeometry.scene_from_stream(obj, "stream")
        except Exception:                           # noqa: BLE001 - optional
            return None

    # ---- outline: what SRC Explorer displays ----
    def outline(self, obj, ctx=None):
        root = OutlineNode("RenderWare stream", kind=outline.CONTAINER,
                           offset=0, size=obj.total_size(),
                           grade=provenance.OBS, claim="rw.header",
                           detail=rwchunk.version_string(obj.version),
                           fields=[
                               ("roots", len(obj.chunks)),
                               ("chunks", obj.node_count()),
                               ("library id", "0x%08X" % obj.version),
                               ("RenderWare", rwchunk.version_string(obj.version)),
                               ("endian", "little"),
                           ], obj=obj)
        for c in obj.chunks:
            root.add(self._node(c))
        return root

    def _node(self, c):
        # A wave bank has a semantic decoder; let it speak for the subtree. It
        # falls back to the structural node if the records do not decode, so an
        # unfamiliar bank still opens.
        if rwaudio.is_bank(c):
            return rwaudio.outline_bank(c, lambda: self._structural_node(c))
        node = self._structural_node(c)
        if c.type_id == rwchunk.ID_GEOMETRY:
            self._annotate_geometry(c, node)
        return node

    def _annotate_geometry(self, chunk, node):
        """Put the decoded mesh summary on the node itself.

        A GUI showing vertex and triangle counts for a GEOMETRY chunk used to
        mean the GUI knowing what a GEOMETRY chunk is and calling a semantic
        decoder itself. It does not need to: `OutlineNode.fields` is already
        the channel, and every viewer renders it. The knowledge belongs here.

        A geometry chunk that will not decode is annotated as undecodable
        rather than dropped — the structural node still opens.
        """
        try:
            mesh = rwgeometry.decode_geometry(chunk, node.label)
        except Exception as exc:                    # noqa: BLE001 - reported
            node.fields["geometry"] = "undecodable: %s" % exc
            return
        lo, hi = mesh.bounds()
        node.fields.update([
            ("vertices", len(mesh.vertices)),
            ("triangles", len(mesh.triangles)),
            ("normals", "yes" if mesh.normals else "no"),
            ("uv sets", len(mesh.uvs)),
            ("prelit colors", "yes" if mesh.colors else "no"),
            ("materials", ", ".join(mesh.materials) or "none"),
            ("morph targets", len(mesh.morph_targets)),
            ("bounds min", "(%.3f, %.3f, %.3f)" % lo),
            ("bounds max", "(%.3f, %.3f, %.3f)" % hi),
        ])
        for mi, mat in enumerate(rwgeometry.decode_materials(chunk)):
            if mat is None:
                continue
            tex = mat.texture
            node.fields["material %d" % mi] = (
                "color %s, surface (amb %.3g, spec %.3g, diff %.3g)%s"
                % (mat.color, mat.ambient, mat.specular, mat.diffuse,
                   "" if tex is None else
                   ", texture %r %s/%s, stream flags: %s" % (
                       tex.name,
                       rwgeometry.FILTER_NAMES.get(tex.filtering,
                                                   "?%d" % tex.filtering),
                       rwgeometry.ADDRESS_NAMES.get(tex.addressing_u,
                                                    "?%d" % tex.addressing_u),
                       rwgeometry.texture_flag_name(tex.flags))))

    def _structural_node(self, c):
        known = c.type_id in rwchunk.ID_NAMES
        note = rwchunk.id_note(c.type_id)
        # Platforms RenderWare's own documentation restricts this id to. Only
        # three ids have one, and saying so beats leaving a reader to wonder why
        # a chunk never turns up in a PS2 file.
        plats = rwchunk.id_platforms(c.type_id)
        if c.inferred_container:
            grade, claim = provenance.INF, "rw.nesting.inferred"
        elif known:
            grade, claim = provenance.OBS, "rw.ids"
        else:
            grade, claim = provenance.UNK, ""

        fields = [
            ("chunk id", "0x%04X" % c.type_id),
            ("name", c.name),
            ("vendor", "%d (%s)" % (rwchunk.vendor_of(c.type_id),
                                    rwchunk.VENDOR_NAMES.get(
                                        rwchunk.vendor_of(c.type_id), "?"))),
            ("payload size", c.size),
            ("library id", "0x%08X" % c.version),
            ("RenderWare", rwchunk.version_string(c.version)),
        ]
        if c.is_container:
            fields.append(("children", len(c.children)))
            fields.append(("nesting", "inferred (heuristic)"
                           if c.inferred_container else "documented id"))
            kind = outline.CONTAINER
            detail = "%d children" % len(c.children)
        else:
            kind = outline.LEAF if known else outline.RAW
            detail = "%d B%s" % (c.size, "" if known else "  (uninterpreted)")
            fields.append(("interpretation",
                           "structure known, payload not modeled" if known
                           else "raw bytes"))
            head = (c.payload or b"")[:16]
            if head:
                fields.append(("first bytes", head.hex(" ")))
        if plats:
            fields.append(("platforms",
                           "%s only -- RenderWare documents this id as "
                           "platform-specific" % " and ".join(plats)))
        if note:
            # An id nobody has *named* can still be an id we have *understood*.
            # Saying so beats rendering it as an anonymous vendor blob.
            fields.append(("in Burnout 2", note))
            if not known:
                grade, claim = provenance.OBS, "rw.unregistered"
        if rwchunk.vendor_of(c.type_id) not in (rwchunk.VEND_CORE,
                                                rwchunk.VEND_AUDIO):
            # Plugin chunks only. Whether the engine reads one is settled --
            # the registry is closed at four ids — so every plugin chunk can
            # say which side of that line it falls on.
            reader = rwchunk.READ_PLUGIN_IDS.get(c.type_id)
            fields.append(("read by the engine",
                           "yes -- registered on %s in %s" % reader if reader
                           else "no -- no stream reader registered; skipped "
                                "by _rwPluginRegistrySkipDataChunks"))

        node = OutlineNode(
            "0x%04X %s" % (c.type_id, c.name), kind=kind,
            offset=c.offset, size=c.total_size, grade=grade, claim=claim,
            detail=detail, fields=fields, obj=c)
        for k in (c.children or ()):
            node.add(self._node(k))
        return node

    # ---- previews: what a viewer can show ----
    def previews(self, obj, ctx=None):
        out = {}
        try:
            scene = rwgeometry.scene_from_stream(obj, "stream")
        except Exception:
            scene = None                    # a viewer failure is never fatal
        if scene is not None and scene.meshes:
            out[preview.SCENE] = scene

        tracks = []
        for bank in rwaudio.banks_in(obj):
            tracks.extend(preview.name_tracks(
                [_audio_track(bank, w) for w in bank.waves],
                [w.name for w in bank.waves]))
            # What a cut file ends before has no name left either. The bound
            # is for a file whose count is damaged as well.
            tracks.extend(preview.AudioTrack(
                "%s / sound %d" % (bank.name or "bank", n + 1),
                cut=preview.MISSING, columns=("-", "-", "-", "-", "0", ""))
                for n in range(len(bank.waves),
                               min(bank.declared_count or 0, 4096)))
        # **Streamed music is 98.43% of every `.rws` byte in the corpus and
        # offered no track at all**, so the Audio tab grayed out over 1,132
        # files that all name a codec. The bank's declared segments now each
        # become a row (2026-12-06); an unsegmented bank remains one row,
        # playable where the codec
        # is one the SDK decodes, listed with its reason where it is not,
        # which is the same contract `_audio_track` already honors.
        from ..tools import xboxrouting
        route_digest = xboxrouting.executable_for(getattr(ctx, "source", ""))
        for bank in rwaudio.music_banks_in(obj):
            tracks.extend(_music_tracks(bank, executable_sha256=route_digest))
        if tracks:
            out[preview.AUDIO] = tracks

        # Native textures anywhere in the tree, not only in a `.dic`. A clump
        # may embed its own dictionary, and the same function serves both.
        try:
            images = rwtexture.image_tracks(rwtexture.decode_all(obj))
        except Exception:                           # noqa: BLE001
            images = []                             # a viewer failure is never fatal
        if images:
            out[preview.IMAGE] = images
        return out

    # ---- build ----
    def build(self, obj, ctx=None):
        # The tail is appended verbatim. Dropping it would make every file that
        # has one fail its own round-trip, which is how "we parse this now"
        # quietly becomes "we lose four bytes of this now".
        out = rwchunk.write_stream(obj.chunks, endian=obj.endian)
        return out + b"".join(raw for _off, raw, _a in obj.tail)

    def spans(self, obj, blob, ctx=None):
        """Chunk headers are interpreted; leaf payloads are carried.

        This is the codec's existing contract expressed as bytes. It reads
        every 12-byte header and rebuilds it from the model, and it carries
        every leaf payload verbatim — which is exactly why it round-trips at
        2.21% modeled on the Xbox corpus.

        Nothing in `rwchunk` had to change: `RwChunk` already records its
        absolute `offset`, so the ledger is derived from the tree the parser
        already built rather than from a second set of hand-written offsets
        that could drift from it.
        """
        led = spans_mod.SpanLedger(len(blob), self.name)
        stream_spans(led, obj)
        return led.seal(reason=spans_mod.PADDING, owner="rw/(trailing)")


def _audio_track(bank, wave):
    """One Wave → a preview.AudioTrack. Undecodable waves still become a row,
    carrying the reason instead of a waveform."""
    src = wave.source
    # The samples are decoded when the row is played, drawn, or exported, as
    # for every other sound. This decoded each one to fill the Duration cell
    # until 2026-12-23, and a bank of an hour of speech opened in its own time.
    ok = rwaudio.decodes(wave)
    note = "" if ok else (
        "%s cannot be played or drawn yet: %s"
        % (wave.label, rwaudio.undecodable_reason(wave)))
    if ok and src.data_type == "VAG":
        note = ("Decoded from PS2 SPU2 ADPCM. Evidence claim rwa.vag "
                "[SUP] -- see the Evidence tab.")
    lasts, cut = 0, ""
    if ok:
        lasts = rwaudio.wave_frames(wave) / float(src.sample_rate or 22050)
        if wave.missing:
            held = len(wave.data)
            cut = preview.cut_short(
                lasts, lasts * (held + wave.missing) / held)
    columns = (
        (src.data_type if src and src.known else "unknown"),
        "%d Hz" % (src.sample_rate if src else 0),
        (src.channels if src else 0),
        "%.2f s" % lasts if ok else "-",
        "%d" % len(wave.data or b""),
        "yes" if wave.is_3d else "",
    )
    return preview.AudioTrack(
        "%s / %s" % (bank.name or "bank", wave.label),
        waveform=wave.decode if ok else None, decodable=ok, note=note,
        columns=columns, offset=wave.offset, size=wave.size,
        raw=wave.data, obj=wave, cut=cut)


def _lasts(bank, rate, segment=None, substream=0):
    """`(frames held, preview.cut_short or "", bytes missing)` of one sound of
    a stream."""
    frames = rwaudio.music_frame_estimate(bank, segment, substream)
    whole = rwaudio.music_frame_estimate(bank, segment, substream, stated=True)
    if frames >= whole or not rate:
        return frames, "", 0
    fmt, held = bank.stream_format, len(bank.payload or b"")
    return (frames, preview.cut_short(frames / float(rate),
                                      whole / float(rate)),
            sum(xadpcm.extent(fmt, substream, k)
                - xadpcm.extent(fmt, substream, k, held)
                for k in (range(len(fmt.segments)) if segment is None
                          else (segment,))))


def _music_tracks(bank, *, executable_sha256=""):
    from ..tools import xboxrouting
    """Expose declared segments individually; preserve the aggregate API below."""
    fmt = getattr(bank, "stream_format", None)
    if fmt is not None and len(fmt.substreams) > 1:
        # Adaptive/surround banks contain independently authored channel groups.
        # Keep those names and channel counts, rather than silently dropping all
        # but group zero or guessing a speaker matrix from a filename suffix.
        tracks, parts = [], set()
        for mix, groups in xboxrouting.named_mixes(bank):
            parts.update(groups)
            groups_of_it = [_lasts(bank, 48000, 0, g) for g in groups]
            frames, cut, _lost = min(groups_of_it)
            held = sum(fmt.segments[0].sizes[g] for g in groups) \
                - sum(p[2] for p in groups_of_it)
            tracks.append(preview.AudioTrack(
                "%s / %s, six speakers" % (bank.stream_name or "Music", mix),
                waveform=lambda g=groups: xboxrouting.decode(bank, "", groups=g),
                decodable=True, name=mix,
                named_by=xboxrouting.NAMED % (mix, mix, mix),
                columns=(bank.codec, "48000 Hz", 6,
                         preview.format_duration(frames / 48000),
                         str(held), ""),
                size=held, obj=bank,
                cut=cut))
        route = None if tracks else xboxrouting.routing(bank, executable_sha256)
        if route is not None:
            frames, cut, _lost = min(_lasts(bank, 48000, 0, g)
                                     for g in range(3))
            tracks.append(preview.AudioTrack(
                "%s / Six speakers" % (bank.stream_name or "Music"),
                waveform=lambda: xboxrouting.decode(bank, executable_sha256),
                decodable=True,
                columns=(bank.codec, "48000 Hz", 6,
                         preview.format_duration(frames / 48000), str(len(bank.payload)), ""),
                note=route.provenance, size=bank.payload_size, obj=bank,
                cut=cut))
        for index, segment in enumerate(fmt.segments):
            for stream, sub in enumerate(fmt.substreams):
                rate = sub.wave.sample_rate
                frames, cut, lost = _lasts(bank, rate, index, stream)
                label = "%s / %s" % (bank.stream_name or "Music", sub.name or "Group %d" % (stream + 1))
                if len(fmt.segments) > 1:
                    label = "%s / %s / %s" % (bank.stream_name or "Music",
                        segment.name or "Segment %d" % (index + 1), sub.name or "Group %d" % (stream + 1))
                tracks.append(preview.AudioTrack(label,
                    waveform=lambda i=index, s=stream: bank.decode(segment=i, substream=s),
                    decodable=bank.decodable,
                    columns=(sub.wave.data_type, "%d Hz" % rate, sub.wave.channels,
                             preview.format_duration(frames / float(rate)) if rate else "-",
                             str(segment.sizes[stream] - lost), ""),
                    note="Channel group %d of %d%s." % (
                        stream + 1, len(fmt.substreams),
                        ", part %d of %d" % (index + 1, len(fmt.segments))
                        if len(fmt.segments) > 1 else ""),
                    name=" / ".join(n for n in (segment.name if len(fmt.segments) > 1 else "", sub.name) if n),
                    named_by="The stream names it %s." % sub.name if sub.name else "",
                    group=preview.HALVES if stream in parts else "",
                    size=segment.sizes[stream] - lost, obj=bank, cut=cut))
        return tracks
    if fmt is None or len(fmt.segments) < 2:
        return [_music_track(bank)]
    aggregate = _music_track(bank)
    rate = fmt.substreams[0].wave.sample_rate
    tracks = []
    for index, segment in enumerate(fmt.segments):
        frames, cut, lost = _lasts(bank, rate, index)
        columns = list(aggregate.columns)
        columns[3] = preview.format_duration(frames / float(rate)) if rate else "-"
        columns[4] = str(segment.sizes[0] - lost)
        label = "%s / %s" % (bank.stream_name or "Music", segment.name or "Segment %d" % (index + 1))
        tracks.append(preview.AudioTrack(
            label, waveform=lambda i=index: bank.decode(segment=i),
            decodable=bank.decodable, columns=columns,
            note="Sound %d of %d in this stream. %s" % (
                index + 1, len(fmt.segments),
                aggregate.note[len(aggregate.cut):].lstrip()),
            name=segment.name or "",
            named_by="The stream names it %s." % segment.name if segment.name else "",
            size=segment.sizes[0] - lost, obj=bank, cut=cut))
    return tracks


def _music_track(bank):
    """One `0x080D` streamed music bank → a `preview.AudioTrack`.

    *Superseded 2026-12-06: this aggregate helper remains unchanged for callers
    wanting the whole bank. The GUI uses `_music_tracks` to expose the stream
    format's declared segments individually. No silence-based cuts are made.*

    **One row, not many.** A wave bank is a bank of waves; a music bank is a
    single stream, so it becomes one track. Where the codec is one the SDK
    decodes the row plays; where it is not, the row still carries the codec's
    name, the stream's own name and the byte extent — which is the contract
    `_audio_track` already honors for an undecodable wave, applied to the
    format that holds 98.43% of the corpus's `.rws` bytes.

    *Superseded 2026-10-11 (XAD-S006): the next paragraph is kept as written.
    The rate is now each substream's `RwaWaveFormat.sampleRate`, read by the
    walked `0x080E` stream format, and the row shows that measured rate.*

    **The sample rate is stated as an assumption and not as a measurement.**
    The dictionary carries one, and it sits inside a variable-length record
    whose start is unsolved — it reads at `+0x0F8` on 65% of files and
    elsewhere on the rest. Playing at the wrong rate is audible and harmless;
    printing a duration derived from a guessed rate would be a wrong number in
    a table, so the duration column says so.

    **The samples are not decoded here.** These banks run to 176 MB and
    `previews()` is called the instant a user opens a file: decoding on the
    listing path made `_EATRAX1.RWS` take **62.04 s to open** against 0.04 s to
    parse. The row is built from what the container already stated — the codec
    name, the stream name, the byte extent — and `AudioTrack` decodes on first
    access to `.waveform`, which is the user selecting or playing the row.
    `decodable` is the codec's own answer, so the list still says truthfully
    which rows will play without decoding one of them.
    """
    playable = bank.decodable
    # XADPCM decodes through the walked 0x080E stream format, which states
    # its substreams' rate and channel count, so that row is not assumed.
    measured = getattr(bank, "measured_rate", None) if playable else None
    if playable and measured:
        note = "%s at the %d Hz the stream states." % (bank.codec, measured)
    elif playable:
        note = ("Decodes as %s from the codec its own 0x080E dictionary names. "
                "**The sample rate is assumed, not measured** -- %d Hz is the "
                "value most dictionaries carry, and the field's offset is not "
                "solved, so pitch and duration may be wrong while the samples "
                "are right."
                % (bank.codec, rwaudio.MUSIC_ASSUMED_RATE))
    else:
        note = "This stream cannot be played yet: %s" % bank.reason()
    # Frames are arithmetic on the payload extent, so the duration column is
    # available without decoding — and it carries the same "assumed rate"
    # caveat it always did, because that is what makes it seconds.
    frames, cut, _lost = _lasts(bank, measured or rwaudio.MUSIC_ASSUMED_RATE) \
        if playable else (0, "", 0)
    if measured:
        columns = (
            bank.codec,
            "%d Hz" % measured,
            bank.stream_format.substreams[0].wave.channels,
            preview.format_duration(frames / float(measured)) if frames else "-",
            "%d" % len(bank.payload or b""),
            "",
        )
    else:
        columns = (
            bank.codec or "unknown",
            "%d Hz (assumed)" % rwaudio.MUSIC_ASSUMED_RATE if playable else "-",
            1 if playable else 0,
            ("%.1f s (at the assumed rate)"
             % (frames / float(rwaudio.MUSIC_ASSUMED_RATE))) if frames else "-",
            "%d" % len(bank.payload or b""),
            "",
        )
    return preview.AudioTrack(
        bank.stream_name or "streamed music", waveform=bank.decode,
        decodable=playable, note=note, columns=columns,
        size=bank.payload_size, raw=bank.payload, obj=bank, cut=cut,
        name=bank.stream_name or "",
        named_by=("The stream names it %s." % bank.stream_name)
        if bank.stream_name else "")


def modelled_fraction(report):
    """Share of a stream's bytes the SDK actually models (0.0 - 1.0).

    Exposed so the project can track format understanding as a number over time
    rather than as prose. A pure container codec sits low by construction; it
    rises as semantic decoders claim leaf payloads.
    """
    total = report.stats.get("bytes_total", 0)
    if not total:
        return 0.0
    return (report.stats.get("bytes_structural", 0)
            + report.stats.get("bytes_semantic", 0)) / float(total)


def stream_spans(led, obj, base=0, path="rw"):
    """Register every chunk of `obj` into `led`, shifted by `base`.

    Public because a stream is not always the whole file. A `.dic` is four
    bytes of prefix followed by a complete RenderWare stream, and its codec
    needs exactly this accounting for the remainder — shifted, not rewritten.
    Factoring it out is what stops a second codec growing its own copy of the
    chunk-walk and drifting from this one.
    """
    for chunk in obj.chunks:
        _chunk_spans(led, chunk, path, base)
    return led


def _chunk_spans(led, chunk, path, base=0):
    """Register one RenderWare chunk and its subtree into `led`.

    Header bytes are interpreted — `type_id`, `size` and `version` are read
    and re-emitted by `write_stream`. Leaf payloads are carried: this codec
    deliberately does not interpret them, and says so rather than counting
    them as understood.

    A chunk whose nesting was guessed by the tiling heuristic is graded `INF`
    rather than `OBS`, so the ledger carries the same uncertainty the model
    already records in `inferred_container`.
    """
    name = "%s/%s" % (path, chunk.name)
    grade = provenance.INF if chunk.inferred_container else provenance.OBS
    led.own(base + chunk.offset, rwchunk.HEADER_SIZE, name + "@header",
            grade=grade, claim="rw.header",
            editability=spans_mod.DERIVED,
            detail="type=0x%04x version=0x%08x" % (chunk.type_id,
                                                   chunk.version))
    body = base + chunk.offset + rwchunk.HEADER_SIZE
    if chunk.is_container:
        for kid in chunk.children:
            _chunk_spans(led, kid, name, base)
        return
    payload = len(chunk.payload or b"")
    if not payload:
        return
    # **A leaf this codec carries is not a leaf nobody understands, and the
    # ledger is right to say `carried` anyway.** `rwaudio` decodes wave banks
    # -- 99.1% of a bank file turns into a playable waveform — and `validate()`
    # counts those bytes as `bytes_semantic`. They are still *carried* here,
    # because `INTERPRETED` means "a parser read it **and can rebuild it**" and
    # `rwaudio` is read-only by construction: there is no audio encoder.
    #
    # Recorded because the opposite change was made and reverted on 2026-08-04.
    # `spans()` and `bytes_semantic` are not two owners of one fact; they answer
    # *"which bytes can we rebuild?"* and *"which bytes has a semantic decoder
    # accounted for?"*, and audio is where the two diverge most. Reporting the
    # second is a job for the codec's own summary, not for this ledger.
    led.carry(body, payload, name + "@payload",
              reason=spans_mod.NOT_MODELLED,
              detail="leaf payload, not interpreted by rwstream")
