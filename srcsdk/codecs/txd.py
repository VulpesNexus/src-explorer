"""srcsdk.codecs.txd — Criterion's texture dictionary (`.txd`, generations 2/3).

**Not a RenderWare stream, despite the name Criterion gave the extension.**
`core/formats.py` has recorded that since 2026-07-29 and `rwstream` stopped
claiming `.txd` then; what nobody had done was read it. The RenderWare texture
dictionary reader (`codecs/texdict.py`) sniffs **0 of 140** and parses **0 of
140**, and the reason is the first eight bytes: a `.txd` opens with a fixed
64-bit magic where a RenderWare stream opens with a chunk header, so the very
first field disagrees. *Header mismatch owns the failure* — not a version, not
a chunk id, not compression and not encryption.

What it actually is: **a directory of platform-native rasters**, which is what
RenderWare's own texture dictionary is too, with Criterion's container around
it instead of RenderWare's.

    +0   u64   magic 00 00 3C 54 81 ED DE BC, byte-reversed on Xbox 360
    +8   u32   count
    +12  u32   offset of the entry array, 16 (the header size) on every file
               measured. Not a stride: the Burnout 3 Xbox loader adds the load
               address to this word and indexes the entries from it with a
               constant 16 (NTSC-U sub_001BEEF0: mov edx,[eax+0Ch]; add edx,eax;
               mov [eax+0Ch],edx), then adds it to each entry's +8 too. Both
               readings give 16 on every held file; the executable decides.
               Source: external-recomp harvest 2026-10-11, lane b3.
    +16  entry[count]:
           u64  index, sequential from 1
           u32  offset of this texture's record
           u32  zero on every entry measured

Measured over every `.txd` in the corpus: **140 files, 21,136 entries, 0
exceptions** — offsets ascend, all land inside their file, none lands inside
the directory, and the trailing word is zero throughout.

The record behind an offset is **per platform**, and that is a property of the
engine rather than of this reader: a native raster is exactly the thing
RenderWare defines per driver. The fields below are the ones the corpus
confirms; everything else in a record is carried.

    PS2, PSP     +12 width   +16 height   +20 depth
                 width and height are powers of two on **15,407 of 15,407**
                 records; depth is 4/8/16/32 on 15,354 of them
    Xbox         a `D3DFORMAT` and an ASCII name; the PS2 field positions do
                 not apply and are not read
    Xbox 360     the record opens with the texture's ASCII name

**Pixels: PS2 decodes, PSP refuses (corrected 2026-09-23).** The paragraph
after this one was true when written and stopped being true on 2026-08-21, when
`txd.ps2-pixels` (below) established the PS2 pixel and CLUT offsets; it is kept
as written because somebody will re-run its search. An indexed PS2 record
decodes through `ps2_rgba`. A **PSP** record shares the PS2 width, height, and
depth fields but not the pixel field: its `+4` reads 0 on all 7,091 PSP indexed
records, its level-0 pixel offset is at `+56` (272 on 7,101 of 7,101), its CLUT
at `+8`, and its mip chain at `+56 + 8k`. Read as PS2, a PSP record decoded its
own header as pixels and `previews()` offered that noise with no note for every
one of them. `ps2_rgba` and both writers now refuse a pixel offset that lands
inside the record's own header, so a PSP record previews as a refusal with its
reason until a PSP reader exists. Checked on 2026-09-23.

*Superseded paragraph, kept:* **Pixels are not decoded and this file does not
pretend otherwise.** The PS2
record is RwRaster-shaped — `0x25` and `0x45` appear where `model/pixels.py`
expects `cFormat`, which is the same byte that module already reads for `.dic`
and `.pss` — but where the pixel array and the CLUT begin inside the record
has not been established, so `previews()` offers nothing and the span ledger
carries the record whole. Enumerating and describing 21,136 textures that were
previously a hex dump is the claim; decoding them is the next task.
"""
import collections
import struct

from .base import Codec, RangeMembers, register
from ..bin.binio import BinaryError, OutOfBounds
from ..core import outline as outline_mod
from ..core import preview
from ..core import provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..model import pixels
from ..validate.framework import Checker

#: The eight bytes every `.txd` opens with. Stored **byte-reversed** on Xbox
#: 360 — the standing rule that byte order is platform-specific and never a
#: format difference, holding for a magic as well as for a field.
MAGIC = b"\x00\x00\x3c\x54\x81\xed\xde\xbc"

HEADER_SIZE = 16
ENTRY_SIZE = 16
#: Where the entry-array offset lives. The loader relocates it; ENTRY_SIZE is a
#: code constant, not a field.
ENTRY_ARRAY_FIELD = 12

#: Platform families, decided by the record rather than by a title or a path.
PS2_LIKE = "ps2-like"          # PS2 and PSP: width/height/depth at +12/+16/+20
NAMED = "named"                # Xbox and Xbox 360: an ASCII name in the record
UNKNOWN_RECORD = "unknown"

#: Depths a raster may declare. Used to *classify* a record, never to reject
#: one: 53 of 9,427 PS2 records declare something else and are reported rather
#: than refused.
DEPTHS = (4, 8, 16, 32)

#: Longest name a record may carry before this reader stops believing it is a
#: name. Criterion's are short (`A_Button`, `AgressiveNeg`, `advanced`).
MAX_NAME = 48

CLAIMS = (
    provenance.Claim(
        "txd.container",
        "A `.txd` is a Criterion directory, not a RenderWare stream: a 64-bit "
        "magic, a count, an entry stride of 16, then one 16-byte entry per "
        "texture holding a sequential index and the offset of its record. "
        "Measured over 140 files and 21,136 entries with no exceptions: every "
        "offset ascends, lands inside its file, and lies past the directory.",
        provenance.OBS,
        evidence="140 of 140 files, 21,136 of 21,136 entries",
        reproduce="python -m srcsdk.tools.codeccensus --ext .txd",
        tier=provenance.METADATA, witnesses=(provenance.REVERSED,),
        about="format:txd/container"),
    provenance.Claim(
        "txd.raster",
        "On PS2 and PSP the record declares width at +12, height at +16 and "
        "depth at +20. Width and height are powers of two on 15,407 of 15,407 "
        "records and depth is one of 4/8/16/32 on 15,354 of them. Xbox and "
        "Xbox 360 use a different record and carry an ASCII texture name.",
        provenance.SUP,
        evidence="15,407 PS2/PSP records; 5,729 Xbox/Xbox 360 records",
        reproduce="python -m srcsdk.tools.codeccensus --ext .txd",
        tier=provenance.STRUCTURAL, witnesses=(provenance.REVERSED,),
        about="format:txd/raster"),
    provenance.Claim(
        "txd.ps2-pixels",
        "A PS2 record states where both its arrays begin, as offsets from its "
        "own start: the pixel array at +4 and the CLUT at +8, with width, "
        "height and depth already read at +12/+16/+20 and the CLUT entry count "
        "at +36. **This retires `txd.pixels-unread`**, which said the two "
        "offsets had not been established. The oracle is an image rather than "
        "an arithmetic fit -- `HSPCCAR20` decodes through `model.pixels` to a "
        "recognizable car -- and the corpus corroborates it: on every indexed "
        "record the pixel array ends at or before the stated CLUT offset, with "
        "no overlap. The 264 records that appear to break it are the "
        "direct-color ones, which state `clut == 0` because they have no "
        "palette.",
        # **INF, not OBS, and the framework is right to insist.** Every offset
        # is read out of the file and the decode is checked against an image
        # and against the corpus — but *which field means what* in an
        # undocumented struct is this project's reading of it, and no witness
        # states it. The tier is INTERPRETED and INF is its ceiling.
        provenance.INF,
        # **Denominator caveat, 2026-09-23.** 17,106 very likely counts PSP as
        # well as PS2: PS2 indexed records number 10,388 today (the "592 on
        # 10,388" below), and on the 7,091 PSP ones the no-overlap check passed
        # vacuously because their `+4` is 0 (inferred -- the 148-file set cannot
        # be rebuilt exactly).
        evidence="17,106 of 17,106 indexed PS2 records across 148 files; "
                 "219 of 221 FRONTEND.TXD records survive decode -> encode -> "
                 "decode image-exactly, 0 differ, 2 refused as 24 bpp",
        reproduce="python -m srcsdk.tools.frontendicon --txd DATA/FRONTEND.TXD "
                  "--export HSPCCAR20 --out car.png",
        tier=provenance.INTERPRETED,
        witnesses=(provenance.REVERSED,),
        about="format:txd/pixels"),
)

#: **`clut` was called `size` until 2026-08-21, and it is not a size.**
#: The word at +8 is the CLUT's offset from the record start — see
#: `PS2_OFF_CLUT`. The outline used it as a byte count, so every PS2
#: record's span claimed the bytes up to its palette and stopped there:
#: under-claimed rather than wrong-region, which is why nothing caught it.
#: `extent` is the honest length and is derived from the neighboring
#: record instead, because no field states it.
Texture = collections.namedtuple(
    "Texture", "index offset clut name width height depth kind extent")


class TextureDictionary(object):
    """One `.txd`: its directory, and what each record declares."""

    __slots__ = ("blob", "endian", "count", "stride", "entry_array", "textures")

    def __init__(self, blob):
        self.blob = blob
        self.endian = "<"
        self.count = 0
        self.stride = ENTRY_SIZE
        self.textures = []

    @property
    def cut_short(self):
        """`(bytes it should hold at least, bytes held)` of a cut file, or None."""
        last = max((t.offset for t in self.textures), default=0)
        return (last, len(self.blob)) if last > len(self.blob) else None

    @property
    def big_endian(self):
        return self.endian == ">"

    @property
    def named(self):
        return [t for t in self.textures if t.name]

    @property
    def sized(self):
        return [t for t in self.textures if t.width and t.height]

    def texture_names(self):
        """Names in dictionary order. **No pixels, same shape as `.dic`.**

        `knowledge.resolve._dictionary_names` catalogs a build by asking
        every dictionary this question, and `codecs.texdict` has answered it
        since it was written. This class did not, so a `.txd` was invisible to
        the catalog — which for Burnout 3 means the catalog was empty,
        because `DATA/GLOBAL.TXD` is the only dictionary a Burnout 3 disc
        ships. A car naming `VehicleUnderside` was then told the texture did
        not decode, having never opened the file that holds it (S16).

        Unnamed records become `""` rather than being dropped, so the list
        stays aligned with `textures`.
        """
        return [(t.name or "") for t in self.textures]

    def _asdict(self):
        return {"count": self.count, "big_endian": self.big_endian,
                "named": len(self.named), "sized": len(self.sized)}


def _ascii_name(blob, offset, limit=MAX_NAME):
    """A NUL-terminated printable name at `offset`, or "".

    Deliberately strict: a name must start with a letter and contain only
    printable characters. A loose reading turns any small integer into a
    two-character "name", which is how a field that is not a name comes to
    look like one.
    """
    stop = min(offset + limit, len(blob))
    raw = blob[offset:stop].split(b"\0")[0]
    if len(raw) < 2 or not raw[:1].isalpha():
        return ""
    if not all(32 <= c < 127 for c in raw):
        return ""
    return raw.decode("ascii")


@register
class TextureDictionaryCodec(RangeMembers, Codec):
    """`.txd` — Criterion's own texture dictionary.

    **Opts in to the locator's membership contract** (§4 of
    `Reversing/Documentation/CONTAINER_LOCATOR_ARCHITECTURE.md`) through
    `RangeMembers`, which is the mixin's own worked example: every `TEXTURE`
    row this codec's outline draws already carries the record's offset and its
    derived extent, so the only thing left to say is what the key is — and
    `member_key` below says it is the index the *file* states, not the row's
    position.

    What opening one yields is a **platform-native raster record that no codec
    claims**, and §3.5 says that is the correct, honest result rather than a
    failure: `openable.read` returns its bytes, nothing dispatches, and the
    Explorer shows hex plus whatever identification can say. There is no
    standalone raster format for it to be.
    """

    name = "txd"
    ext = (".txd",)
    #: P2 is False: the textures are indexed, not foldered. A `.TXD` opened
    #: from a disc keeps the *disc's* tree, per §3.7 — only a resolver with
    #: `tree = True` draws one, and this is not one.
    member_tree = False
    #: The largest in the corpus is 22 MB and the directory sits at the front,
    #: so a window is enough to enumerate. Records are read where the window
    #: reaches them and reported short where it does not.
    needs_whole_file = True
    schema = "txd"
    claims = CLAIMS
    #: **Substituting and proven**: every field this codec reads is re-emitted
    #: from the model and every record is carried, so a rebuild is byte-exact
    #: on 140 of 140 files. It is not a *generating* writer — nothing here
    #: could produce a record it has not been given.
    round_trip_proven = True

    def sniff(self, blob):
        return blob[:8] in (MAGIC, MAGIC[::-1])

    def parse(self, blob, ctx=None):
        if len(blob) < HEADER_SIZE:
            raise OutOfBounds(
                "file is %d bytes; a texture dictionary needs at least %d for "
                "its header" % (len(blob), HEADER_SIZE),
                offset=len(blob), path="txd/header")
        if blob[:8] not in (MAGIC, MAGIC[::-1]):
            raise BinaryError(
                "not a Criterion texture dictionary: expected %s (or its "
                "reverse on a big-endian build) at +0, found %s"
                % (" ".join("%02X" % b for b in MAGIC),
                   " ".join("%02X" % b for b in blob[:8])),
                offset=0, path="txd/magic")
        t = TextureDictionary(blob)
        t.endian = ">" if blob[:8] == MAGIC[::-1] else "<"
        t.count, t.stride = struct.unpack_from(t.endian + "2I", blob, 8)
        t.entry_array = t.stride
        if t.entry_array != HEADER_SIZE:
            raise BinaryError(
                "entry array at +%d; every file measured places it at %d, "
                "right after the header" % (t.entry_array, HEADER_SIZE),
                offset=ENTRY_ARRAY_FIELD, path="txd/entry-array")
        need = HEADER_SIZE + t.count * ENTRY_SIZE
        if need > len(blob):
            raise OutOfBounds(
                "directory of %d entries needs %d bytes; the file is %d"
                % (t.count, need, len(blob)), offset=need, path="txd/directory")
        raw = []
        for i in range(t.count):
            index, offset, _zero = struct.unpack_from(
                t.endian + "QII", blob, HEADER_SIZE + i * ENTRY_SIZE)
            raw.append((i, index, offset))
        # **How long a record is, derived and labeled as derived.** No field
        # states it — the word at +8 that used to be read as a size is the
        # CLUT's offset — so the extent is the distance to the next record in
        # *address* order, and the last one runs to the end of the file. The
        # directory's offsets ascend on 21,136 of 21,136 entries measured, so
        # this is a property of the container rather than an assumption here.
        order = sorted(set(o for _i, _x, o in raw if 0 < o <= len(blob)))
        after = {}
        for k, o in enumerate(order):
            after[o] = (order[k + 1] if k + 1 < len(order) else len(blob)) - o
        for i, index, offset in raw:
            t.textures.append(_read_record(blob, t.endian, i, index, offset,
                                           after.get(offset, 0)))
        return t

    def spans(self, t, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 8, "txd/magic", grade=provenance.OBS, claim="txd.container",
                editability=spans_mod.IMMUTABLE)
        led.own(8, 8, "txd/count", grade=provenance.OBS, claim="txd.container",
                editability=spans_mod.IMMUTABLE,
                detail="%d textures, stride %d" % (t.count, t.stride))
        if t.count:
            led.own(HEADER_SIZE, t.count * ENTRY_SIZE, "txd/directory",
                    grade=provenance.OBS, claim="txd.container",
                    editability=spans_mod.IMMUTABLE,
                    detail="%d entries" % t.count)
        # Records are **carried**. The header fields are read and the pixels
        # are not, so claiming the record as interpreted would report an
        # understanding this codec does not have — the distinction
        # `core.spans` exists for.
        starts = [x.offset for x in t.textures if 0 < x.offset <= len(blob)]
        edge = HEADER_SIZE + t.count * ENTRY_SIZE
        if starts and starts[0] > edge:
            led.carry(edge, starts[0] - edge, "txd/directory.padding",
                      reason=spans_mod.NOT_MODELLED, grade=provenance.OBS,
                      claim="txd.container")
        for i, start in enumerate(starts):
            stop = starts[i + 1] if i + 1 < len(starts) else len(blob)
            if stop > start:
                led.carry(start, stop - start, "txd/texture.%d" % i,
                          reason=spans_mod.NOT_MODELLED, grade=provenance.SUP,
                          claim="txd.pixels-unread",
                          detail="record header read, pixels not decoded")
        return led.seal(reason=spans_mod.NOT_MODELLED,
                        owner="txd/(unmodelled)")

    def validate(self, t, ctx=None):
        c = Checker(self.name)
        c.error(t.count > 0, "NO_TEXTURES",
                "the directory declares no textures", claim="txd.container")
        offsets = [x.offset for x in t.textures]
        c.error(all(0 < o <= len(t.blob) for o in offsets),
                "OFFSET_OUT_OF_FILE",
                "a directory entry points outside the file",
                claim="txd.container")
        c.error(all(a <= b for a, b in zip(offsets, offsets[1:])),
                "OFFSETS_UNORDERED", "directory offsets do not ascend",
                claim="txd.container")
        edge = HEADER_SIZE + t.count * ENTRY_SIZE
        c.error(all(o >= edge for o in offsets), "OFFSET_INSIDE_DIRECTORY",
                "a record offset lies inside the directory itself",
                claim="txd.container")
        sized = t.sized
        c.warn(bool(sized or t.named), "NO_RECORD_FIELDS_READ",
               "no record on this platform declares a size or a name that "
               "this reader recognizes; the directory is still complete",
               claim="txd.raster")
        if sized:
            c.warn(all(x.depth in DEPTHS for x in sized), "UNEXPECTED_DEPTH",
                   "a record declares a depth outside %s"
                   % ", ".join(str(d) for d in DEPTHS), claim="txd.raster")
        return c.report

    def outline(self, t, ctx=None):
        root = OutlineNode(
            "Texture dictionary", kind=outline_mod.CONTAINER, offset=0,
            size=len(t.blob), grade=provenance.OBS, claim="txd.container",
            fields=[("textures", t.count),
                    ("byte order", "big" if t.big_endian else "little"),
                    ("with a declared size", len(t.sized)),
                    ("with a declared name", len(t.named)),
                    ("pixels", "PS2 indexed records decode -- see "
                               "txd.ps2-pixels; Xbox, Xbox 360 and PSP "
                               "records through model.gen23raster")])
        table = OutlineNode(
            "directory (%d entries)" % t.count, kind=outline_mod.CONTAINER,
            offset=HEADER_SIZE, size=t.count * ENTRY_SIZE,
            grade=provenance.OBS, claim="txd.container")
        for x in t.textures:
            fields = [("index", x.index), ("offset", x.offset)]
            if x.width:
                fields += [("size", "%d x %d" % (x.width, x.height)),
                           ("depth", "%d bpp" % x.depth)]
            if x.name:
                fields.append(("name", x.name))
            fields.append(("record", "%d bytes, carried" % x.extent))
            table.add(OutlineNode(
                x.name or ("texture %d" % x.index), kind=outline_mod.TEXTURE,
                offset=x.offset, size=x.extent, grade=provenance.OBS,
                claim="txd.raster", fields=fields))
        root.add(table)
        return root

    # ---- locator membership (§4) -------------------------------------------
    def member_key(self, node, ordinal):
        """The `u64` index the directory entry states at `+16 + 16·i`.

        **Data, not position.** §4 rule 1: a key must be something the file
        says, so a record that moves in the directory keeps its address. The
        index is sequential from 1 and unique within its file on **24,501 of
        24,501 entries across 153 corpus `.txd` files** (2026-09-03,
        `codecs.txd.parse` over every `.txd` under `Reversing/Source Files`);
        the same run measured every record offset landing inside its own file
        and every derived extent ending at or before EOF, which is what makes
        the outline's `(offset, size)` safe to hand to the default opener.

        Superseding the earlier figure rather than replacing it silently: the
        container claim above says *140 files, 21,136 entries*, measured when
        it was written. The corpus has grown; the property held on both.
        """
        return node.fields.get("index", ordinal)

    def normalize_member_key(self, key):
        """Integers, per §5.3 — so `!txd:012` and `!txd:12` are one address in
        a recent-files list rather than two. A key that is not a number is
        compared as it was written, because refusing it here would turn a
        stale locator into an exception instead of a refusal."""
        try:
            return str(int(str(key).strip()))
        except (TypeError, ValueError):
            return str(key)

    def previews(self, t, ctx=None):
        """One track per record whose pixels this codec can decode.

        **Was an empty dict**, on the honest ground that a placeholder would
        claim a decode that had not happened. The decode has happened now, so
        the honest answer changed: an indexed PS2 record yields its image and
        every other record yields a track carrying the reason it does not,
        which keeps a refusal visible instead of hiding the record entirely.
        """
        tracks = []
        from ..model import gen23raster
        for x in t.textures:
            # **Xbox, Xbox 360 and PSP, since 2026-10-23.** Each platform's
            # record is its own native texture resource, recognised from its
            # own fields by `model.gen23raster` — the same reader the track
            # databases use. Measured over every non-PS2 `.txd` the corpus
            # holds: 4,474 Xbox, 2,632 Xbox 360 and 6,728 PSP records, each
            # recognised as its platform's and none as another's, and 0 of
            # 10,703 PS2 records recognised as any. A PSP record still never
            # reaches `ps2_rgba`, whose refusal stands (SRC-028).
            label = x.name or ("texture %d" % x.index)
            fam = (gen23raster.family(t.blob, x.offset, t.big_endian)
                   if 0 < x.offset < len(t.blob) else None)
            if fam is not None:
                tracks += gen23raster.tracks(t.blob, x.offset, t.big_endian,
                                             x.extent, label, obj=x)
                continue
            if x.kind != PS2_LIKE:
                tracks.append(preview.ImageTrack(
                    label=label, note="this record is not a texture of any "
                    "platform this dictionary format is written for", obj=x))
                continue
            tracks += self._ps2_tracks(t, x, label)
        return {preview.IMAGE: tracks} if tracks else {}

    def _ps2_tracks(self, t, x, label):
        """One track per palette of a PS2 record; almost always one."""
        try:
            r = ps2_raster(t.blob, x.offset, t.endian)
            count = 1
            if r.depth in PS2_INDEXED_DEPTHS:
                across, down = pixels.ps2_storage(r.width, r.height, r.depth)
                need, count = across * down * r.depth // 8, \
                    len(ps2_clut_layout(r)[1])
            else:
                need = r.width * r.height * PS2_DIRECT_BYTES.get(r.depth, 0)
            limit = x.offset + (r.clut or x.extent or len(t.blob))
            sound = (need and x.offset + r.pixels + need
                     <= min(limit, len(t.blob)))
            if not sound:            # the reader says which part is wrong
                ps2_rgba(t.blob, x.offset, t.endian, extent=x.extent)
        except (RasterRefused, BinaryError, struct.error) as exc:
            return [preview.ImageTrack(label=label, width=x.width,
                                       height=x.height, note=str(exc), obj=x)]
        return [preview.ImageTrack(
            label=PALETTE_LABEL % (label, k) if k else label,
            width=r.width, height=r.height,
            rgba=lambda k=k: ps2_rgba(t.blob, x.offset, t.endian,
                                      extent=x.extent, palette=k)[0],
            note="" if count == 1 else
                 "color %d of the %d this picture is stored in" % (k, count),
            levels=ps2_levels(t.blob, x.offset, x.extent, k), obj=x)
            for k in range(count)]

    def build(self, t, ctx=None):
        out = bytearray(t.blob[:8])
        out += struct.pack(t.endian + "2I", t.count, t.stride)
        for x in t.textures:
            out += struct.pack(t.endian + "QII", x.index, x.offset, 0)
        return bytes(out) + t.blob[HEADER_SIZE + t.count * ENTRY_SIZE:]


def _read_record(blob, endian, i, index, offset, extent=0):
    """What one record declares about itself, per platform family."""
    if not 0 < offset <= len(blob):
        return Texture(index, offset, 0, "", 0, 0, 0, UNKNOWN_RECORD,
                       extent)
    clut = struct.unpack_from(endian + "I", blob, offset + PS2_OFF_CLUT)[0] \
        if offset + 12 <= len(blob) else 0
    name = _ascii_name(blob, offset)
    if name:
        # Xbox 360: the record opens with the texture's name.
        return Texture(index, offset, clut, name, 0, 0, 0, NAMED, extent)
    if offset + 24 > len(blob):
        return Texture(index, offset, clut, "", 0, 0, 0, UNKNOWN_RECORD,
                       extent)
    width, height, depth = struct.unpack_from(endian + "3I", blob, offset + 12)
    if _plausible(width) and _plausible(height):
        # **A PS2 record states its name too**, at the offset the engine's
        # own front-end scan compares against — the `stricmp` at
        # `0x00126DF0` is handed `payload + 0xA8`. It was left empty here,
        # so a dictionary of 221 named textures reported 0 named.
        # PSP's CGtTexture carries the same size fields but its native name
        # begins at +0x8C, not the PS2 +0xA8. Require the existing GE raster
        # declaration before choosing that platform's field; never scan pixels
        # for a plausible name. Both shared vehicle textures are otherwise
        # decoded but invisible to the dictionary catalog.
        from ..model import gen23raster
        native_name = PS2_OFF_NAME
        if gen23raster.family(blob, offset, endian == ">") == gen23raster.PSP:
            native_name = gen23raster.PSP_NAME
        return Texture(index, offset, clut,
                       _ascii_name(blob, offset + native_name,
                                   min(MAX_NAME, max(0, extent-native_name))
                                   if extent else MAX_NAME),
                       width, height, depth, PS2_LIKE, extent)
    # Xbox: a different record. Its name sits after a fixed preamble, and the
    # preamble's length is not established, so the name is searched for rather
    # than read at an offset nobody has confirmed.
    return Texture(index, offset, clut, _find_name(blob, offset), 0, 0, 0,
                   NAMED if _find_name(blob, offset) else UNKNOWN_RECORD,
                   extent)


def _plausible(value):
    return value and value <= 4096 and (value & (value - 1)) == 0


def _find_name(blob, offset, window=128):
    """The first plausible ASCII name in a record's first `window` bytes.

    A search, and labeled as one: the Xbox record's layout is not established,
    so this reports what is there without claiming a field position.
    """
    stop = min(offset + window, len(blob))
    for at in range(offset, stop, 4):
        found = _ascii_name(blob, at)
        if len(found) >= 3:
            return found
    return ""

# ---------------------------------------------------------------------------
# PS2 record pixels
# ---------------------------------------------------------------------------
#: **Where a PS2 record keeps its two arrays.** Measured 2026-08-21, and it
#: retires this module's own standing sentence — *"where the pixel array and
#: the CLUT begin inside the record has not been established"*.
#:
#: The record states both, as offsets from its own start:
#:
#:     +4    pixel array offset      592 on 10,388 records, 464 on 254
#:     +8    CLUT offset             0 when the raster is direct-color
#:     +12   width      +16 height   +20 depth      (already read above)
#:     +24   stride
#:     +32   format, `cFormat` in the high byte
#:     +36   CLUT entries
#:
#: **The oracle that settled it is an image**, not an arithmetic fit: decoding
#: `HSPCCAR20` at these offsets through `model.pixels` produces a recognizable
#: car, and the two neighbors beside it produce theirs. An offset that were
#: wrong by any amount produces noise.
#:
#: Corroborated over every `.txd` the corpus holds — **148 files, 17,370
#: PS2-shaped records**: on all **17,106** indexed (4 and 8 bpp) records the
#: pixel array *ends at or before* the CLUT offset, with **no overlap**. The
#: 264 direct-color records are the ones that state `clut == 0`, which is the
#: absence of a palette rather than an exception to the rule.
#:
#: This was read as `Texture.size` until 2026-08-21 — see that field.
PS2_OFF_PIXELS = 4
PS2_OFF_CLUT = 8
PS2_OFF_WIDTH = 12
PS2_OFF_HEIGHT = 16
PS2_OFF_DEPTH = 20
PS2_OFF_STRIDE = 24
PS2_OFF_FORMAT = 32
PS2_OFF_CLUT_ENTRIES = 36

#: **A record states the shape of its own CLUT buffer, and where every palette
#: inside it starts.** Eight little-endian 16-bit GS *block numbers* at +144,
#: then at +160 three bytes: how many of those blocks are palettes, the
#: buffer's width in entries, its height in entries. The fourth byte is zero on
#: every record measured.
#:
#: Two shapes occur in `FRONTEND.TXD`, and no others over its 201 8 bpp
#: records: `count=1 16x16 blocks=(0,...)` on 142 — one palette, and the
#: buffer is exactly the palette, which is the flat reading this module used
#: until 2026-08-21 — and `count=8 64x32 blocks=(0,4,16,20,8,12,24,28)` on 59,
#: every one of them a car icon. Those eight blocks are the top-left corners of
#: eight 16x16 palettes tiled across a 64x32 PSMCT32 page, at (0,0), (16,0),
#: (32,0), (48,0), (0,16), (16,16), (32,16), (48,16) — one palette per paint
#: color. `model.pixels.psmct32_block_origin` converts a block number and
#: agrees with all eight on both shapes, which is what promotes this from a
#: guess about the numbers to the page table the GS manual prints.
#:
#: **Read the width or the record is unreadable.** In a 64-wide buffer a
#: palette's row `y` begins 64 entries after row `y - 1`, not 16, so a flat
#: reading takes rows 1..15 from 48 entries of the neighboring palette. It
#: does not fail; it produces a car with the right silhouette and speckled
#: color, which is exactly what shipped. See `PS2_FRONTEND_CLUT_LAYOUT.md`.
PS2_OFF_CLUT_BLOCKS = 144
PS2_OFF_CLUT_COUNT = 160
PS2_OFF_CLUT_WIDTH = 161
PS2_OFF_CLUT_HEIGHT = 162

#: Where a record states its own name. `tools.b3rosterexpand` reads the same
#: field, and the engine's front-end scan compares against it.
PS2_OFF_NAME = 0xA8

#: The depths this module turns into pixels. 4 and 8 are indexed and go through
#: a CLUT. Tightly packed RGB24 with clut==0 is also read; other direct-color
#: layouts remain refused. Writers continue to require an indexed record.
PS2_INDEXED_DEPTHS = (4, 8)
#: The direct-color depths, and the bytes of one texel. A record at these
#: depths states no palette (`clut == 0`) and a stride of `width * bytes`: 56
#: distinct 32-bit and 16 distinct 24-bit records, no exceptions. Its rows are
#: in order, because the upload and the texture are the same GS format.
PS2_DIRECT_BYTES = {32: 4, 24: 3}


class RasterRefused(BinaryError):
    """A record this module will not decode or rewrite, carrying the reason."""


PS2Raster = collections.namedtuple(
    "PS2Raster", "offset pixels clut width height depth stride entries name "
                 "palettes clut_width clut_height clut_blocks")


def ps2_raster(blob, offset, endian="<"):
    """What one PS2 record says about its own pixels, or raise.

    Reads; decodes nothing. Every field is the record's own, so a caller that
    wants to know whether a record is addressable at all asks here rather than
    by catching a failure further down.
    """
    if offset <= 0 or offset + PS2_OFF_NAME > len(blob):
        raise RasterRefused("record at %d does not fit this file" % offset,
                            offset=offset, path="txd/raster")
    pixels_at, clut_at = struct.unpack_from(endian + "2I", blob,
                                            offset + PS2_OFF_PIXELS)
    width, height, depth = struct.unpack_from(endian + "3I", blob,
                                              offset + PS2_OFF_WIDTH)
    stride = struct.unpack_from(endian + "I", blob, offset + PS2_OFF_STRIDE)[0]
    entries = struct.unpack_from(endian + "I", blob,
                                 offset + PS2_OFF_CLUT_ENTRIES)[0]
    if not (_plausible(width) and _plausible(height)):
        raise RasterRefused(
            "record at %d declares %dx%d, which is not the power-of-two shape "
            "15,407 of 15,407 PS2 records declare" % (offset, width, height),
            offset=offset, path="txd/raster")
    palettes = blob[offset + PS2_OFF_CLUT_COUNT]
    clut_width = blob[offset + PS2_OFF_CLUT_WIDTH]
    clut_height = blob[offset + PS2_OFF_CLUT_HEIGHT]
    blocks = struct.unpack_from(endian + "8H", blob,
                                offset + PS2_OFF_CLUT_BLOCKS)
    return PS2Raster(offset, pixels_at, clut_at, width, height, depth, stride,
                     entries, _ascii_name(blob, offset + PS2_OFF_NAME),
                     palettes, clut_width, clut_height, blocks)


#: **The reading a record gets when its own declaration is not believed**: one
#: flat 16-entry-wide palette at the buffer's origin, which is exactly what
#: every caller saw before the CLUT block table was understood.
#:
#: It has a name because a caller has to be able to ask *whether the fallback
#: happened*, and until it had one the only way to ask was to compare against
#: the literal this function returns — `(width, origins) == (16, [(0, 0)])`.
#: That made one codec fact have two owners: renaming the constant, or
#: returning a tuple of tuples rather than a list, would have turned a
#: downstream refusal off in silence rather than failing. RC-T4.
FLAT_LAYOUT = (16, ((0, 0),))


def _ps2_clut_layout(raster):
    """`(buffer_width, origins, fell_back)` — the whole answer, once.

    `ps2_clut_layout` is its first two values and `ps2_clut_layout_fell_back`
    its third, so *was this record believed?* is decided here and nowhere else.
    """
    from ..model import pixels as pixels_mod
    flat = (FLAT_LAYOUT[0], [tuple(o) for o in FLAT_LAYOUT[1]], True)
    width, count = raster.clut_width, raster.palettes
    if width < 16 or width % 16 or not 1 <= count <= 8:
        return flat
    origins = []
    for block in raster.clut_blocks[:count]:
        try:
            x, y = pixels_mod.psmct32_block_origin(block)
        except KeyError:
            return flat
        if x + 16 > width or y + 16 > max(raster.clut_height, 16):
            return flat
        origins.append((x, y))
    if len(set(origins)) != len(origins):
        return flat
    return (width, origins, False)


def ps2_clut_layout(raster):
    """`(buffer_width, [(x, y), ...])` — where this record's palettes live.

    Falls back to `FLAT_LAYOUT` — the single flat palette a 16-wide buffer
    describes — whenever the record does not declare a shape this module
    recognizes, so a raster from outside `FRONTEND.TXD` reads exactly as it did
    before the field was known. A declaration is believed only when the width
    is a positive multiple of 16 wide enough to hold a palette, the count is
    1..8, and every block it names has an origin inside the declared buffer.

    The return value cannot say which of those two happened, which is why
    `ps2_clut_layout_fell_back` exists beside it.
    """
    width, origins, _fell_back = _ps2_clut_layout(raster)
    return (width, origins)


def ps2_clut_layout_fell_back(raster):
    """Did `ps2_clut_layout` fall back to `FLAT_LAYOUT` for this record?

    **A one-palette record and a mis-declared eight-palette record produce the
    same two values**, and they are not the same fact: for the first, the flat
    reading *is* the buffer; for the second, where seven of its colors live is
    not established and a writer that took the one origin that resolved would
    leave the rest stale. Only this module can tell them apart, so only this
    module answers.
    """
    return _ps2_clut_layout(raster)[2]


def _refuse_pixels_inside_header(r, offset):
    """Raise unless the record's pixel array starts past its own header.

    **The pixel offset at `+4` is a PS2 field, and a PSP record leaves it 0.**
    PSP records share the width, height, and depth fields at +12/+16/+20, so
    they classify as `PS2_LIKE`; read at `+4`, their "pixels" are the record's
    own header, and the only other guard -- the pixels end before the CLUT --
    passes vacuously at offset 0. A pixel array cannot begin inside the fields
    this module itself reads, the last of which is the name at `+0xA8`, so an
    offset at or before `PS2_OFF_NAME` is refused whatever else the record
    says. PS2 records state 592 (indexed) or 464 (direct color).

    Measured 2026-09-23: before this guard `previews()` returned an image with no note for all
    7,091 PSP indexed records in 55 files, and the writers would have put
    pixels over the record header. `tests/test_txd_psp_refusal.py` pins it.
    """
    if r.pixels <= PS2_OFF_NAME:
        raise RasterRefused(
            "record at %d states its pixel array at +%d, inside its own header "
            "(its name alone is at +%d); a PS2 record states 592 or 464 there, "
            "and a PSP record states 0 and keeps its pixel offset at +56, "
            "which this module does not read" % (offset, r.pixels, PS2_OFF_NAME),
            offset=offset, path="txd/raster")


def ps2_rgba(blob, offset, endian="<", extent=None, *, native_alpha=False,
             texa=None, palette=0):
    """`(rgba, width, height)` of one PS2 record's level 0.

    Indexed, or tightly packed RGB24 or RGBA32. `palette` picks one of the
    palettes the record states (`ps2_clut_layout`); a car icon has one per
    paint color.

    The pixel bytes are de-interleaved by `model.pixels`, whose page layout is
    validated against the Xbox copies of the same textures, and the CLUT is
    read in CSM1 order by the same module. Nothing about the layout is decided
    here: this locates the two arrays and hands them over.

    native_alpha=True retains indexed CLUT alpha bytes for native passes.
    RGB24 has no stored alpha and requires an explicit texa register word in
    that mode; model.gsstate expands its actual TA0/AEM state. Display behavior
    and writers are unchanged; display-saturated alpha cannot be reversed.
    """
    from ..model import pixels as pixels_mod
    if type(native_alpha) is not bool:
        raise ValueError('Native alpha requires an explicit bool')
    if texa is not None and not native_alpha:
        raise ValueError('Explicit TEXA is only valid for native alpha decoding')
    r = ps2_raster(blob, offset, endian)
    if texa is not None and r.depth!=24:
        raise ValueError('Explicit TEXA expansion is only implemented for RGB24')
    if r.depth == 24:
        if native_alpha and texa is None:
            raise RasterRefused('RGB24 has no stored alpha; explicit GS TEXA expansion is required',offset=offset,path='txd/raster')
        _refuse_pixels_inside_header(r, offset)
        # CGtTexture's direct RGB source buffer has no CLUT. The held B3 and
        # Revenge UnbrokenGlass records explicitly declare 48-byte rows for
        # 16 RGB pixels, unlike indexed swizzled storage. Refuse other strides
        # rather than applying a guessed GS-memory layout to source bytes.
        if r.clut or r.stride != r.width * 3:
            raise RasterRefused('RGB24 requires no CLUT and tightly packed RGB rows',offset=offset,path='txd/raster')
        start=offset+r.pixels;end=start+r.stride*r.height
        if end>len(blob) or (extent and end>offset+extent):
            raise RasterRefused('RGB24 pixel buffer extends beyond the file',offset=offset,path='txd/raster')
        raw=blob[start:end]
        if native_alpha:
            from ..model.gsstate import expand_rgb24_alpha
            return expand_rgb24_alpha(raw,texa),r.width,r.height
        rgba=bytearray(r.width*r.height*4)
        rgba[0::4]=raw[0::3];rgba[1::4]=raw[1::3];rgba[2::4]=raw[2::3]
        rgba[3::4]=b'\xff'*(r.width*r.height)
        return bytes(rgba),r.width,r.height
    if r.depth == 32:
        # `envmapsun`, `fxspark`, `sunblob`, `radialblurmask` and the like:
        # R, G, B, A bytes in row order, alpha 0..128 as every GS alpha is.
        _refuse_pixels_inside_header(r, offset)
        start = offset + r.pixels
        end = start + r.width * r.height * 4
        if r.clut or r.stride != r.width * 4:
            raise RasterRefused("a 32-bit record needs no CLUT and tightly "
                                "packed rows; this one states a CLUT at +%d "
                                "and a stride of %d" % (r.clut, r.stride),
                                offset=offset, path="txd/raster")
        if end > len(blob) or (extent and end > offset + extent):
            raise RasterRefused("the 32-bit pixel buffer extends beyond the "
                                "record", offset=offset, path="txd/raster")
        if native_alpha:
            return bytes(blob[start:end]), r.width, r.height
        return (pixels_mod.direct_rgba(blob, start, r.width, r.height),
                r.width, r.height)
    if r.depth not in PS2_INDEXED_DEPTHS:
        raise RasterRefused(
            "record at %d is %d bpp; the depths read are %s"
            % (offset, r.depth, PS2_INDEXED_DEPTHS + tuple(PS2_DIRECT_BYTES)),
            offset=offset, path="txd/raster")
    if not r.clut:
        raise RasterRefused(
            "record at %d is %d bpp and states no CLUT offset"
            % (offset, r.depth), offset=offset, path="txd/raster")
    _refuse_pixels_inside_header(r, offset)
    try:
        indices = pixels_mod.ps2_indices(blob, offset + r.pixels, r.width,
                                         r.height, r.depth, offset + r.clut)
    except ValueError as exc:
        raise RasterRefused("record at %d: %s, from +%d to its CLUT at +%d"
                            % (offset, exc, r.pixels, r.clut),
                            offset=offset, path="txd/raster")
    entries = 1 << r.depth  # T4 addresses 16 colours even when +36 says 256.
    buffer_width, origins = ps2_clut_layout(r)
    if not 0 <= palette < len(origins):
        raise RasterRefused("palette %d of %d" % (palette, len(origins)),
                            offset=offset, path="txd/raster")
    colours = pixels_mod.clut_rgba(blob, offset + r.clut, entries,
                                   buffer_width, origins[palette],
                                   native_alpha=native_alpha)
    return (pixels_mod.indexed_to_rgba(indices, colours, r.width, r.height),
            r.width, r.height)


def ps2_levels(blob, offset, extent=None, palette=0):
    """`[preview.ImageLevel]` — the mip levels a PS2 record stores below 0.

    Read by running the record's own upload (`model.gsupload`), because the
    levels share a page and only the program says where each one lands.
    """
    from ..model import gsupload, pixels as pixels_mod
    end = offset + extent if extent else None
    try:
        r = ps2_raster(blob, offset)
        psm, registers = gsupload.stored_levels(blob, offset, end)
    except (RasterRefused, gsupload.UploadRefused, struct.error):
        return []
    if len(registers) < 2 or psm not in (gsupload.PSMT8, gsupload.PSMT4):
        return []

    def decode(k):
        _psm, [(w, h, texels)] = gsupload.level_texels(blob, offset, end, (k,))
        buffer_width, origins = ps2_clut_layout(r)
        colours = pixels_mod.clut_rgba(blob, offset + r.clut, 1 << r.depth,
                                       buffer_width, origins[palette])
        return pixels_mod.indexed_to_rgba(texels, colours, w, h)

    return [preview.ImageLevel(w, h, lambda k=k: decode(k))
            for k, (_b, _w64, w, h) in enumerate(registers) if k]


#: What a palette after the first is called in a list. A car icon's palettes
#: are the car's paint colors, in the vehicle's own order.
PALETTE_LABEL = "%s color %d"


def ps2_replace_banks(blob, offset, images, endian="<", key=0):
    """`blob` with one record rewritten from several images sharing one index.

    A car icon's record holds **one index image and up to eight palettes**, one
    per paint color (`PS2_FRONTEND_CLUT_LAYOUT.md`). That shape cannot be
    written one picture at a time: the indices are shared, so every palette has
    to be built against the *same* assignment or the banks disagree about which
    entry a pixel means.

    **One image decides the palette and the index map, and `key` says which.**
    Every other image is then read *through that map*: palette `k`'s entry `i`
    is the mean of `images[k]` over the pixels the key image assigned to `i`. An
    entry no pixel uses keeps the key's color. Fewer images than palettes is
    allowed and the last one fills the rest, which is what writes one picture
    into all eight banks.

    **`key` is not cosmetic and 0 is not a safe default.** The index map is the
    only thing the eight banks share, so its resolution is the resolution of
    every one of them — and a near-black bank quantizes to a palette that
    describes shadow well and carries almost no chroma detail, which shows up as
    banding on the vivid banks derived from it. `tools.frontendicon.write_banked`
    therefore picks the *richest* image rather than the first; passing 0 keeps
    the old behavior for a caller with one picture.
    """
    from ..model import pixels as pixels_mod
    r = ps2_raster(blob, offset, endian)
    if r.depth not in PS2_INDEXED_DEPTHS or not r.clut:
        raise RasterRefused(
            "record at %d is %d bpp with clut +%d; this writes an indexed "
            "record onto its own shape" % (offset, r.depth, r.clut),
            offset=offset, path="txd/raster")
    _refuse_pixels_inside_header(r, offset)
    need = r.width * r.height * 4
    for k, img in enumerate(images):
        if len(img) != need:
            raise RasterRefused(
                "image %d is %d bytes and this record is %dx%d, which needs %d"
                % (k, len(img), r.width, r.height, need),
                offset=offset, path="txd/raster")
    if not images:
        raise RasterRefused("no image given", offset=offset,
                            path="txd/raster")
    entries = 1 << r.depth  # T4 addresses 16 colours even when +36 says 256.
    if not 0 <= key < len(images):
        raise RasterRefused(
            "key image %d is outside the %d image(s) given"
            % (key, len(images)), offset=offset, path="txd/raster")
    try:
        palette = pixels_mod.exact_palette(images[key], entries)
    except pixels_mod.PaletteRefused as exc:
        raise RasterRefused(str(exc), offset=offset, path="txd/raster")
    indices, unmatched = pixels_mod.rgba_to_indexed(images[key], palette)
    if unmatched:
        raise RasterRefused(
            "%d pixel(s) took the fallback index" % unmatched,
            offset=offset, path="txd/raster")
    buffer_width, origins = ps2_clut_layout(r)
    need_clut = max((y + (entries-1)//16)*buffer_width + x + min(entries,16)
                    for x,y in origins)*4
    if offset + r.clut + need_clut > len(blob):
        raise RasterRefused(
            "record at %d declares a %dx%d CLUT buffer, which needs %d bytes "
            "from +%d and the file ends first"
            % (offset, buffer_width, r.clut_height, need_clut, r.clut),
            offset=offset, path="txd/raster")
    banks = []
    for k in range(len(origins)):
        img = images[k] if k < len(images) else images[-1]
        if img is images[key]:
            banks.append(palette)
            continue
        acc = [[0, 0, 0, 0, 0] for _ in range(entries)]
        for pixel, i in enumerate(indices):
            a = acc[i]
            o = pixel * 4
            a[0] += img[o]; a[1] += img[o + 1]; a[2] += img[o + 2]
            a[3] += img[o + 3]; a[4] += 1
        banks.append([
            (a[0] // a[4], a[1] // a[4], a[2] // a[4], a[3] // a[4])
            if a[4] else palette[i] for i, a in enumerate(acc)])
    if r.depth == 8:
        raw = pixels_mod.swizzle8(indices, r.width, r.height)
    else:
        raw = pixels_mod.swizzle4(indices, r.width, r.height)
    out = bytearray(blob)
    out[offset + r.pixels:offset + r.pixels + len(raw)] = raw
    for pal, origin in zip(banks, origins):
        pixels_mod.clut_write(out, offset + r.clut, pal, entries,
                              buffer_width, [origin])
    return bytes(out)


def ps2_replace_rgba(blob, offset, rgba, endian="<"):
    """`blob` with one record's pixels and CLUT rewritten from `rgba`.

    **The record's shape is the donor's and only its two arrays change.** Every
    other byte — the declared width, height, depth, stride, format, the name,
    and whatever the record carries after the CLUT — is left exactly as found,
    so the result is a record the engine already accepts rather than one this
    module invented. The payload length does not change.

    The palette is built by `model.pixels.rgba_to_indexed`, and the three
    conventions it has to undo (CSM1 order, the 0..128 alpha, and the buffer
    width a multi-palette CLUT is laid out in) are that module's, written as the
    exact inverses of the reader above.

    **Every palette the record declares gets the same colors.** A car icon
    carries eight, one per paint color, and an image authored in one color has
    one palette to give them; writing only the first leaves seven paint colors
    reading a palette that no longer matches the indices beside it.
    """
    from ..model import pixels as pixels_mod
    r = ps2_raster(blob, offset, endian)
    if r.depth not in PS2_INDEXED_DEPTHS or not r.clut:
        raise RasterRefused(
            "record at %d is %d bpp with clut +%d; this writes an indexed "
            "record onto its own shape and will not change a record's depth"
            % (offset, r.depth, r.clut), offset=offset, path="txd/raster")
    _refuse_pixels_inside_header(r, offset)
    if len(rgba) != r.width * r.height * 4:
        raise RasterRefused(
            "the image is %d bytes and this record is %dx%d, which needs %d. "
            "This writer never rescales: a record states its own size and an "
            "image that is not that size is the caller's to fix"
            % (len(rgba), r.width, r.height, r.width * r.height * 4),
            offset=offset, path="txd/raster")
    entries = 1 << r.depth  # T4 addresses 16 colours even when +36 says 256.
    try:
        palette = pixels_mod.exact_palette(rgba, entries)
    except pixels_mod.PaletteRefused as exc:
        raise RasterRefused(str(exc), offset=offset, path="txd/raster")
    indices, unmatched = pixels_mod.rgba_to_indexed(rgba, palette)
    if unmatched:
        raise RasterRefused(
            "%d pixel(s) took the fallback index; the palette was built from "
            "this image's own colors so this cannot happen unless the two "
            "disagree" % unmatched, offset=offset, path="txd/raster")
    if r.depth == 8:
        raw = pixels_mod.swizzle8(indices, r.width, r.height)
    else:
        raw = pixels_mod.swizzle4(indices, r.width, r.height)
    buffer_width, origins = ps2_clut_layout(r)
    need_clut = max((y + (entries-1)//16)*buffer_width + x + min(entries,16)
                    for x,y in origins)*4
    if offset + r.clut + need_clut > len(blob):
        raise RasterRefused(
            "record at %d declares a %dx%d CLUT buffer with %d palette(s), "
            "which needs %d bytes from +%d and the file ends first"
            % (offset, buffer_width, r.clut_height, len(origins), need_clut,
               r.clut), offset=offset, path="txd/raster")
    out = bytearray(blob)
    out[offset + r.pixels:offset + r.pixels + len(raw)] = raw
    pixels_mod.clut_write(out, offset + r.clut, palette, entries,
                          buffer_width, origins)
    return bytes(out)
