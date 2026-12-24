"""
srcsdk.codecs.texdict — Criterion texture dictionaries (.dic).

A `.dic` is a standard RenderWare TEXDICTIONARY stream, in one of two container
revisions:

  * **bare** — the chunk begins at offset 0. Burnout 1 (September 12 2001, RW 3.1).
  * **counted** — four bytes of texture count, then the chunk. Burnout 2 (RW 3.4).

The count is why no codec could open a Burnout 2 `.dic` before: the four bytes
stop the chunk tree tiling from offset 0, so `rwstream.parse()` raised on every
one and `identify()` returned None. Which revision a file is comes from probing
the file (`_dictionary_at`), never from knowing which game shipped it — see
`FIRST_BURNOUT1_ASSET.md`.

The engine says so itself. Both Xbox load sites — `CRenderer::Init` for
`frontend/global.dic` and the `CMenuGfx` loader for `frontend/frontend.dic` --
run the same five-call sequence:

    stream = RwStreamOpen(rwSTREAMFILENAME, rwSTREAMREAD, "frontend/global.dic");
    RwStreamRead(stream, buf, 4);                 /* consume four bytes */
    if (RwStreamFindChunk(stream, 0x16, 0, 0))    /* rwID_TEXDICTIONARY */
        dict = RwTexDictionaryStreamRead(stream);
    RwStreamClose(stream, 0);

`buf` is a 4-byte stack local in both functions and **is never read again**.
The engine skips the prefix; it does not interpret it. So this codec preserves
the value from the file rather than recomputing one, and reports disagreement
as a finding instead of silently normalizing it.

What the four bytes *are* is a separate question the corpus answers: the prefix
equals the dictionary's own STRUCT texture count, and equals the number of
TEXTURENATIVE chunks, on all three Burnout 2 files across two platforms
(119/119/119, 80/80/80, 120/120/120). Three independent numbers agreeing three
times is the invariant `validate()` enforces — and because nothing in the
reader enforces it, a file that broke it would be a genuine finding rather than
a parse error.

Scope. This codec models the *container*: the prefix, and the chunk tree
underneath it, delegated to `rwstream` so there is exactly one implementation of
the RenderWare stream in the SDK. The interior of a TEXTURENATIVE chunk is
**read** by `codecs.rwtexture` — descriptor and pixels both, on every layout
the corpus holds pixels for — and **carried verbatim** by this codec, which is
not a contradiction but the whole design: understanding a payload and rewriting
it are separate jobs, and only the second has to be byte-exact.

A dictionary can therefore be opened, inspected, viewed as images, restructured
and rewritten byte-exact today. What it cannot do is *re-encode* a raster from an
image — that would need a GS page interleaver and a CLUT quantizer, and nothing
in the SDK writes pixels.

Stdlib-only.
"""
import struct

from . import rwstream, rwtexture
from .base import Codec, get_codec, register
from ..bin import rwchunk
from ..bin.binio import BinaryError
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker
from ..core.counts import counted

PREFIX_SIZE = 4

#: Offsets at which a `.dic`'s TEXDICTIONARY chunk may begin. Burnout 1 writes
#: a bare RenderWare dictionary; Burnout 2 prepends a 4-byte texture count that
#: its loader reads and discards (`RwStreamRead(stream, buf, 4)`). Nothing else
#: differs — same chunk id, same tree underneath — so the revision is chosen
#: by looking at the file rather than by knowing which game it came from.
_DICT_OFFSETS = (0, PREFIX_SIZE)


def _dictionary_at(blob):
    """Offset of a whole-file TEXDICTIONARY chunk, or None.

    As strict as `rwstream.sniff` at each candidate offset: the declared size
    must *reach* EOF, not merely fit inside it, so a file belonging to a
    catalogued-but-undecoded format is not captured (Known Issue 5).
    """
    for off in _DICT_OFFSETS:
        if len(blob) < off + rwchunk.HEADER_SIZE:
            continue
        t, sz, ver = struct.unpack_from("<III", blob, off)
        if t != rwchunk.ID_TEXDICTIONARY or sz == 0:
            continue
        if not rwchunk.plausible_version(ver):
            continue
        if off + rwchunk.HEADER_SIZE + sz == len(blob):
            return off
    return None


class TexDictionary(object):
    """Domain model: one `.dic` — the count prefix plus its RenderWare stream.

    `stream` is a `rwstream.RwStream`, so every capability that codec already
    has (walk, find, retarget, byte-exact rebuild) applies unchanged to a
    dictionary's contents.
    """

    def __init__(self, prefix, stream):
        #: The 4 bytes at +0 as read, or **None** for a revision that has no
        #: count prefix. Burnout 1's dictionaries are a bare RenderWare
        #: TEXDICTIONARY; Burnout 2 prepends the count. Same container either
        #: way, so one parser serves both and this field records which it was.
        self.prefix = prefix
        self.stream = stream

    @property
    def prefixed(self):
        return self.prefix is not None

    @property
    def prefix_size(self):
        """Bytes before the RenderWare stream: 4 when prefixed, else 0."""
        return PREFIX_SIZE if self.prefixed else 0

    @property
    def revision(self):
        """Which container revision this file is, named from its own bytes."""
        return "counted" if self.prefixed else "bare"

    # ---- shape ----
    @property
    def dictionary(self):
        """The root TEXDICTIONARY chunk, or None."""
        return self.stream.find(rwchunk.ID_TEXDICTIONARY)

    @property
    def textures(self):
        """Every TEXTURENATIVE chunk, in stream order."""
        return self.stream.find_all(rwchunk.ID_TEXTURENATIVE)

    @property
    def declared_count(self):
        """Texture count from the dictionary's own STRUCT, or None.

        RenderWare writes this as {u16 numTextures, u16 deviceId} in 3.4 and as
        a u32 in the older form. Burnout 2's dictionaries carry deviceId 0 on
        both platforms, so the two readings coincide; this takes the low u16,
        which is correct under either.
        """
        d = self.dictionary
        st = d.child(rwchunk.ID_STRUCT) if d is not None else None
        if st is None or len(st.payload or b"") < 4:
            return None
        return struct.unpack_from("<H", st.payload, 0)[0]

    @property
    def version(self):
        return self.stream.version

    def descriptors(self):
        """Every texture's decoded descriptor, index-aligned with `textures`.

        Entries are None only where the platform id itself is unrecognised.
        GameCube is *recognized and declined*: it yields a descriptor naming
        `rwID_GAMECUBE` with no pixels, because a dictionary the SDK cannot
        fully model must still open and still say what it is holding. Burnout 2
        ships no GameCube `.dic`; Burnout 1's March 6 2002 prototype ships 110
        such textures, and they are what that path exists for.
        """
        return rwtexture.decode_all(self.stream)

    def texture_names(self):
        """Names of the contained textures, in dictionary order.

        Available on both platforms without decoding a single pixel: PS2 keeps
        the name in a STRING chunk, Xbox in a fixed 32-byte field of the native
        header. Unnamed entries become '' rather than being skipped, so the
        list stays aligned with the dictionary.
        """
        return [("" if d is None else d.name) for d in self.descriptors()]

    def find(self, name):
        """The TEXTURENATIVE chunk for `name`, or None.

        The SDK's answer to the lookup the engine does at runtime with
        `RwTexDictionaryFindNamedTexture`.
        """
        for chunk, desc in zip(self.textures, self.descriptors()):
            if desc is not None and desc.name == name:
                return chunk
        return None

    # ---- structural equality for the round-trip harness ----
    def __eq__(self, other):
        return (isinstance(other, TexDictionary)
                and self.prefix == other.prefix
                and self.stream == other.stream)

    def __ne__(self, other):
        return not self.__eq__(other)

    def __repr__(self):
        return "TexDictionary(%d textures, %s, %s)" % (
            len(self.textures),
            "prefix=%d" % self.prefix if self.prefixed else "bare",
            rwchunk.version_string(self.version))


@register
class TexDictionaryCodec(Codec):
    name = "texdict"
    ext = (".dic",)
    platform = "any"
    schema = None                       # a file format, not a DWARF struct
    # The container knowledge is rwstream's; this codec adds the prefix.
    claims = None                       # set below, once CLAIMS exists
    round_trip_proven = True            # srcsdk/tests/test_texdict.py, 3 files

    # ---- identification ----
    def sniff(self, blob):
        """A TEXDICTIONARY chunk header at +4 that tiles to the end of file.

        Deliberately as strict as `rwstream.sniff`, and for the same reason: a
        loose content test captures files belonging to formats the project has
        cataloged but not decoded (Known Issue 5). Requiring the declared size
        to *reach* EOF rather than merely fit inside it is what makes this a
        structural statement about the whole file.
        """
        return _dictionary_at(blob) is not None

    # ---- parse ----
    def parse(self, blob, ctx=None):
        if len(blob) < rwchunk.HEADER_SIZE:
            raise ValueError("not a texture dictionary: %d bytes is too short"
                             % len(blob))
        # One parser, two revisions. Which one this file is comes from the file:
        # a TEXDICTIONARY at +0 is bare, at +4 it is preceded by the count.
        # Falling back to +4 keeps the original behavior for anything the
        # strict test does not recognize, so the diagnostics below are unchanged.
        start = _dictionary_at(blob)
        if start is None:
            start = PREFIX_SIZE
        prefix = (struct.unpack_from("<I", blob, 0)[0] if start == PREFIX_SIZE
                  else None)
        # Endianness is a property of the format, not of the target: see
        # rwstream.parse and claim rw.endian. The prefix precedes the stream.
        try:
            chunks = rwchunk.parse_stream(blob[start:], endian=rwchunk.LE)
        except BinaryError as e:
            raise ValueError(_why_not(blob, e))
        obj = TexDictionary(prefix, rwstream.RwStream(chunks, rwchunk.LE))
        if obj.dictionary is None:
            raise ValueError(
                "not a texture dictionary: no TEXDICTIONARY (0x%04X) chunk "
                "after the 4-byte prefix; root is 0x%04X %s"
                % (rwchunk.ID_TEXDICTIONARY, chunks[0].type_id,
                   chunks[0].name))
        return obj

    # ---- validate ----
    def validate(self, obj, ctx=None):
        c = Checker("texdict")
        native = len(obj.textures)
        declared = obj.declared_count

        c.error(obj.dictionary is not None, "NO_DICTIONARY",
                "file holds no TEXDICTIONARY chunk", "dic.prefix")

        # The invariant that ties the file's headers to its contents. Nothing
        # in the reader enforces it — the engine discards the prefix and
        # RwTexDictionaryStreamRead trusts the STRUCT — so a violation is a
        # real finding about the asset, not a parser complaint.
        # A bare dictionary (Burnout 1) has no prefix, so it cannot disagree
        # with one. Absence of the field is a property of the revision, not a
        # fault, and the counted-revision invariant still applies where it does.
        if obj.prefixed:
            c.error(obj.prefix == native, "PREFIX_MISMATCH",
                    "the 4-byte prefix says %d textures, the stream holds %d "
                    "TEXTURENATIVE chunks" % (obj.prefix, native), "dic.count")
        if declared is not None:
            c.error(declared == native, "STRUCT_MISMATCH",
                    "the dictionary's STRUCT says %d textures, the stream "
                    "holds %d" % (declared, native), "dic.count")

        c.warn(native > 0, "EMPTY_DICTIONARY",
               "dictionary contains no textures", "dic.count")

        c.count("textures", native)
        c.count("prefix", obj.prefix if obj.prefixed else -1)
        c.count("bytes_prefix", obj.prefix_size)

        # Names are what makes a dictionary usable, and a duplicate name would
        # make RwTexDictionaryFindNamedTexture ambiguous -- the engine returns
        # the first match, so a second entry would be unreachable.
        names = [n for n in obj.texture_names() if n]
        dupes = sorted(set(n for n in names if names.count(n) > 1))
        c.warn(not dupes, "DUPLICATE_TEXTURE_NAME",
               "%s more than once and only the first is "
               "reachable by name: %s"
               % (counted(len(dupes), "name occurs", "names occur"),
                  ", ".join(dupes[:6])),
               "rwtex.native")
        c.warn(len(names) == native, "UNNAMED_TEXTURE",
               "%d of %d textures expose no name" % (native - len(names),
                                                     native),
               "rwtex.native")
        rep = c.done()
        rep.extend(rwtexture.validate_textures(obj.descriptors(), "texdict"))
        # One file, one answer (SDK_SPEC 8.2): the container's own findings
        # belong in this report rather than in a second one the caller has to
        # know to ask for.
        rep.extend(get_codec("rwstream").validate(obj.stream, ctx))
        return rep

    # ---- build ----
    def build(self, obj, ctx=None):
        """Prefix as read, then the stream rebuilt by its own codec.

        The prefix is re-emitted from the model rather than recomputed from the
        texture count on purpose. Recomputing would make any file whose prefix
        disagreed with its contents fail to round-trip, converting a *finding*
        (`PREFIX_MISMATCH`) into a data loss. `validate()` is where that
        disagreement gets reported; `build()`'s job is to be faithful.
        """
        head = struct.pack("<I", obj.prefix) if obj.prefixed else b""
        return head + rwchunk.write_stream(obj.stream.chunks,
                                           endian=obj.stream.endian)

    # ---- spans ----
    def spans(self, obj, blob, ctx=None):
        """Four interpreted bytes, then rwstream's own accounting, shifted.

        The prefix is graded DERIVED: it is a count, so an editor that adds or
        removes a texture must recompute it rather than hand-edit it. It is
        *interpreted* even though the engine discards it, because this codec
        reads it and rebuilds it — which is what the distinction means.
        """
        led = spans_mod.SpanLedger(len(blob), self.name)
        if obj.prefixed:
            led.own(0, PREFIX_SIZE, "dic/texture_count",
                    grade=provenance.OBS, claim="dic.prefix",
                    editability=spans_mod.DERIVED,
                    detail="%d textures; read and discarded by the engine"
                           % obj.prefix)
        rwstream.stream_spans(led, obj.stream, base=obj.prefix_size, path="dic")
        return led.seal(reason=spans_mod.PADDING, owner="dic/(trailing)")

    # ---- outline ----
    def previews(self, obj, ctx=None):
        """Every texture in the dictionary, decoded where the corpus allows.

        The Explorer's Image tab and `ImageTrack` both predate any pixel
        decoder — the seam was declared "so the viewer and the decoder can be
        built in either order". This is the other half arriving: no GUI change
        was needed for 230 textures to become viewable.
        """
        tracks = rwtexture.image_tracks(obj.descriptors())
        return {preview.IMAGE: tracks} if tracks else {}

    def outline(self, obj, ctx=None):
        declared = obj.declared_count
        descs = obj.descriptors()
        summary = rwtexture.summarise(descs)
        root = OutlineNode(
            "Texture dictionary", kind=outline.CONTAINER,
            offset=0, size=obj.prefix_size + obj.stream.total_size(),
            grade=provenance.OBS, claim="dic.prefix",
            detail="%d textures" % len(obj.textures),
            fields=[
                ("textures", len(obj.textures)),
                ("count prefix", obj.prefix),
                ("declared in STRUCT",
                 "not present" if declared is None else declared),
                ("library id", "0x%08X" % obj.version),
                ("RenderWare", rwchunk.version_string(obj.version)),
                ("native platform",
                 ", ".join("%s x%d" % kv
                           for kv in sorted(summary["platforms"].items()))
                 or "unrecognised"),
                ("descriptors decoded",
                 "%d of %d" % (summary["decoded"], summary["textures"])),
                ("pixel bytes", summary["pixel_bytes"]),
                ("images", "%d of %d render"
                 % (summary["rendered"], summary["textures"])),
            ], obj=obj)
        if obj.prefixed:
            root.add(OutlineNode(
                "count prefix", kind=outline.LEAF, offset=0, size=PREFIX_SIZE,
                grade=provenance.OBS, claim="dic.prefix",
                detail="%d" % obj.prefix,
                fields=[
                    ("value", obj.prefix),
                    ("read by the engine",
                     "yes -- RwStreamRead(stream, buf, 4)"),
                    ("used by the engine", "no -- buf is never read again"),
                ]))
        rw = get_codec("rwstream")
        by_offset = {d.offset: d for d in descs if d is not None}
        for c in obj.stream.chunks:
            node = rw._node(c)
            _annotate(node, by_offset)
            root.add(node)
        return root


def _annotate(node, by_offset):
    """Put each texture's decoded descriptor on its own outline node.

    Keyed by chunk offset rather than by walk order: the two orders agree
    today, but an offset is what the node actually is, and a mismatch would
    show as a missing annotation rather than as a texture labeled with its
    neighbor's dimensions.

    That safety property is the reason a defect lived here undetected until
    2026-07-29. This used to subtract the count prefix's size from the node
    offset before looking it up, on the reasonable assumption that a prefixed
    dictionary's chunk offsets are file-relative while a descriptor's are
    stream-relative. They are not — `rwstream` numbers both from the start of
    the stream — so the subtraction over-corrected by four bytes and **no
    descriptor was ever annotated on a prefixed dictionary.** Unprefixed
    Burnout 1 dictionaries were unaffected, because there the correction was
    zero, which is precisely why it went unnoticed: the case that worked was the
    one being read while the code was written. All 319 of Burnout 2's
    descriptors decoded correctly the whole time and none of them reached the
    Explorer.
    """
    d = by_offset.get(node.offset)
    if d is not None:
        node.label = "%s  %s" % (node.label, d.name or "(unnamed)")
        node.detail = "%dx%d %s" % (d.width or 0, d.height or 0,
                                    d.platform_name)
        # Field names follow RenderWare's own structures — `_rwD3D8NativeTexture`
        # for the filter/address word, `_rwSkyNativeRaster` and
        # `_rwD3D8NativeRaster` for the raster — so that a reader who has the
        # SDK open sees the same names in both places.
        node.fields.update([
            ("texture name", d.name),
            ("mask name", d.mask or "(none)"),
            ("size", "%d x %d" % (d.width or 0, d.height or 0)),
            ("depth", "%s bpp" % d.depth),
            ("numMipLevels", d.levels),
            ("native platform", "%s (%s)" % (
                d.platform_name,
                "FOURCC 'PS2\\0'" if d.platform == rwtexture.PLATFORM_PS2
                else "RwPlatformID %d" % (d.platform or 0))),
            ("raster format", "0x%04X -- %s" % (d.format_code or 0,
                                                d.format_name or "unnamed")),
            ("filtering", rwtexture.FILTER_NAMES.get(
                d.filtering, "?%s" % d.filtering)),
            ("addressing", "%s / %s" % (
                rwtexture.ADDRESS_NAMES.get(d.addressing_u, "?"),
                rwtexture.ADDRESS_NAMES.get(d.addressing_v, "?"))),
            ("pixel bytes", d.pixel_bytes),
        ])
        if d.raster_type_name:
            node.fields["raster type"] = d.raster_type_name
        # PS2 only: `_rwSkyNativeRaster.version`. Absent on every other driver,
        # so the row is absent too rather than reading "n/a".
        if d.raster_version is not None:
            node.fields["raster version"] = d.raster_version_name
        # Xbox only: `_rwD3D8NativeRaster.dxtFormat`, holding a D3DFORMAT.
        if d.compression is not None:
            node.fields["dxtFormat"] = "%s -- %s" % (
                d.compression,
                rwtexture.XBOX_COMPRESSION_HINT.get(
                    d.compression, "block size not measured for this code"))
        if d.extra_bytes:
            node.fields["non-pixel bytes"] = (
                "%d = two 80-byte GS transfer packets + a %d-entry CLUT"
                % (d.extra_bytes,
                   rwtexture.PS2_CLUT_ENTRIES.get(d.depth, 0)))
        # Tell the truth about the image. This row used to read "not decoded"
        # unconditionally, including on the 319 textures that do decode.
        node.fields["image"] = d.note() or "decoded"
    for kid in node.children:
        _annotate(kid, by_offset)


def _why_not(blob, err):
    """Explain a failed parse in terms a user can act on.

    Worth the code: the one other shape of `.dic` the project has ever seen is
    an *unprefixed* dictionary, and saying so is the difference between a
    diagnosable file and a stack trace.
    """
    head = struct.unpack_from("<I", blob, 0)[0] if len(blob) >= 4 else None
    if head == rwchunk.ID_TEXDICTIONARY:
        return ("not a Burnout 2 texture dictionary: the file begins with a "
                "TEXDICTIONARY chunk directly, with no 4-byte count prefix. "
                "Burnout 2's loader consumes four bytes before searching for "
                "chunk 0x16, so this is a different dictionary layout "
                "(observed in the Burnout 1 September 12 2001 prototype). "
                "Underlying error: %s" % err)
    return "not a texture dictionary: %s" % err


# ---------------------------------------------------------- provenance -------
CLAIMS = (
    provenance.Claim(
        "dic.prefix",
        "A Burnout 2 .dic file is four bytes followed by a standard "
        "RenderWare TEXDICTIONARY (0x0016) stream. The engine reads the four "
        "bytes and discards them.",
        provenance.OBS,
        builds=("Xbox Debug March 2003", "PS2 Retail", "Xbox Retail"),
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        evidence="Both callers of RwTexDictionaryStreamRead@0x001399F0 in the "
                 "Xbox Debug build -- CRenderer::Init@0x001120C4 for "
                 "frontend/global.dic and the CMenuGfx loader@0x0003DAEA for "
                 "frontend/frontend.dic -- call "
                 "RwStreamRead@0x00139F00(stream, buf, 4) before "
                 "RwStreamFindChunk@0x0013A080(stream, 0x16, 0, 0). In both "
                 "functions `buf` is a 4-byte stack local that is never read "
                 "afterward, so the value is skipped rather than "
                 "interpreted. All three Burnout 2 .dic files parse under this "
                 "rule and rebuild byte-exact; none parses without it.",
        reproduce="python -m unittest srcsdk.tests.test_texdict"),
    provenance.Claim(
        "dic.count",
        "The four-byte prefix equals the number of TEXTURENATIVE chunks in "
        "the dictionary, and equals the texture count in the dictionary's own "
        "STRUCT chunk.",
        provenance.OBS,
        builds=("PS2 Retail", "Xbox Retail"),
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        evidence="Three files, two platforms, three agreeing numbers each: "
                 "PS2 FRONTEND/GLOBAL.DIC 119/119/119, Xbox "
                 "Frontend/frontend.dic 80/80/80, Xbox Frontend/global.dic "
                 "120/120/120. The agreement is not enforced anywhere in the "
                 "reader -- the engine discards the prefix and "
                 "RwTexDictionaryStreamRead trusts the STRUCT -- so it is a "
                 "property of the asset, checked by validate() as "
                 "PREFIX_MISMATCH / STRUCT_MISMATCH.",
        reproduce="python -m unittest srcsdk.tests.test_texdict"),
)

TexDictionaryCodec.claims = CLAIMS + rwchunk.CLAIMS + rwtexture.CLAIMS


def register_texture_provider():
    """Claim `.dic` in `model.texturecapability`'s registry. RC-T3.

    Same shape as `codecs.pss`'s and deliberately the same factory: a
    dictionary and a world are one answer with two readers, and writing the
    verbs and the refusal sentences out twice is how the two come to disagree.
    """
    from ..model import texturecapability as tc
    from ..model import textureedit as te
    return tc.register(tc.flat_provider(
        "dictionary", (".dic",), TexDictionaryCodec, te.dictionary_sites,
        __name__))
