"""
srcsdk.codecs.bsm — the per-car engine sound model (`.bsm`).

**This is an authoring format whose data ships baked into another file**, which
is the whole reason it is interesting. The standalone `.bsm` files exist on
Burnout 2's 2002 PS2 prototypes and the Aug 6 2002 demo disc and nowhere else;
retail ships none. The payload, minus the 4-byte version word, is embedded in
every `.rcx` in the corpus at `RaceCarStreamStructure.mapBSMTrees` (offset
3292) — slot 0 the `E` model, slot 1 the `A` model, slot 2 null on all 26 cars
checked — **including retail, on PS2, GameCube and Xbox**. See RF21: a file
type that stops shipping was not cut.

What the model is
-----------------
A car's engine audio, built from named waves that live in the companion `.RWS`
dictionary and crossfaded across the rev range. Layer names are
self-describing — `fund` (fundamental), `char` (character), `exh1..3`
(exhaust) — and numeric ones are **RPM points**: `COUPECS` uses
`scg2039 / scg3670 / scg5733`, `USMUSCS` uses `msc1627 / msc2596 / msc4114`.
Verified against the wave dictionary: every layer name in `COUPECSA.BSM` and
`COUPECSE.BSM` resolves in `COUPECSA.RWS` / `COUPECSE.RWS`.

Two models per car: `E` carries 8 layers (7 on `ROADCS`, 6 on `ROAD`), `A`
carries 3. The three-letter sample prefix differs between them for the same car
(`COUPECS` → `scb` in `A`, `scg` in `E`), so they draw on different sample
sets rather than being two halves of one.

How the file is framed — and how it ends
-----------------------------------------
**There is no count field.** Measured over all 96 files in the corpus:

  * header word 1 is **always 8**. It equaled the layer count on the 40
    eight-layer files by coincidence, and calling it a count is the trap this
    format sets.
  * no header word encodes the count; the six words are constant per model
    kind.
  * the file is **self-delimiting**: `last_name_offset + stride - 16 ==
    filesize` holds on **96 of 96**.

So the reader walks records until the file is exhausted and provably never
over- or under-reads. The stride is per-file — 608 on 94 files, **752** on
both `DRIVEEDE.BSM` — and is read from the gap between records 1 and 2 rather
than from any field. The first gap is `stride - 8`, except on the four files
whose header word 5 is 48 rather than 32, where it is `stride + 8`.

Why `build()` is refused
------------------------
`round_trip_proven` is **False**, deliberately. This codec models the framing
(header, record boundaries, names, and the floats it can name) but **not the
~600 bytes inside each record**. A `build()` that carried those through
unchanged would produce a byte-exact round trip that proves nothing about
understanding — exactly the vacuous pass `validate.roundtrip` was taught to
refuse, and the reason `bgv`'s `build()` was withdrawn. Write support waits on
the record interior.

The interior, as the compiler declares it (added 2026-11-12)
------------------------------------------------------------
*Everything above is kept as first written; this section says what it left
open.* The August 5 2002 PS2 prototype's DWARF (`dwarf1/b2_dwarf.sqlite`)
declares three classes, and a `.bsm` is the 4-byte version word followed by a
**pointer-fixup image** of them (decoded; `walk()` below)::

    CSoundCarEngine       8    +0 m_FirstPartial      CSoundEnginePartial *
                               +4 m_WaveDictionary    RwaWaveDict *
    CSoundEnginePartial  16    +0 m_WaveName          char *   (a union with
                                  m_Voice             CManagedVoice *)
                               +4 m_Flags             anonymous class, 4 bytes
                               +8 m_FirstGraph        CSoundPartialGraph *
                              +12 m_NextPartial       CSoundEnginePartial *
    CSoundPartialGraph  144    +0 m_NextGraph         CSoundPartialGraph *
                               +4 m_XAxis             int
                               +8 m_YAxis             int
                              +12 m_NumPointsInUse    int
                              +16 m_XPoints           64 bytes
                              +80 m_YPoints           64 bytes

The store erases array types, so "16 floats" for the two point arrays is
**derived** (64 bytes / 4) and then measured: every one of the 3,888 graphs in
the corpus has `m_NumPointsInUse` in 0..16, X non-decreasing over the points
in use, and zeros in both arrays past them.

**Every stored pointer is an offset from byte 4 of the file, and 0 is null**
(inferred from the walk closing; the loader's fixup was not read). Walked that
way, **156 of 156** held Burnout 2 `.bsm` files tile exactly: the version
word, the engine, 927 partials, 3,888 graphs, 849 NUL-terminated wave names,
and zero padding of 7, 8, or 15 bytes after 703 of those names account for
every byte, with no overlap (observed, 2026-11-12; `tests/test_bsmwalk.py`).

What that explains in the text above, without contradicting a measurement:

  * header word 1, "always 8", is `m_FirstPartial`: the first partial sits
    eight bytes after byte 4. Word 2 is `m_WaveDictionary`, 0 in every file.
  * words 3 to 6 are the **first partial** itself: `m_WaveName` (24, or 0 on
    an `E` model, whose first partial has no name), `m_Flags`,
    `m_FirstGraph` (32, 48, or 24), and `m_NextPartial`.
  * the strides are arithmetic: 16 (partial) + 16 (name and padding) + 4
    graphs of 144 = 608, and with 5 graphs, 752. The "first gap" of
    `stride - 8` or `stride + 8` is the first name's field being 8 or 24
    bytes long instead of 16.
  * an `E` model's "header bytes between word 6 and the first record" are
    its nameless first partial's six graphs.

Still open: what the axis codes mean (`m_XAxis` takes 0..4 and `m_YAxis`
0..6 here; the members are declared `int` and no enumeration was matched to
them), what `m_Flags` holds (0 on 300 partials, 1 on 627), and whether
`m_WaveDictionary` is ever non-zero in a file. `build()` stays refused: this
section adds a reader and changes no writer.

Stdlib-only.
"""
import struct

from .base import Codec, register
from ..bin.binio import BinaryError, OutOfBounds
from ..core import outline as outline_mod
from ..core import provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

VERSION = 1
#: A layer's name sits 16 bytes into its record; the last record's tail is what
#: makes the file self-delimiting.
NAME_IN_RECORD = 16
#: Observed strides. Not a whitelist — the stride is measured per file — but a
#: value outside this set is worth a warning, because two is not a pattern.
KNOWN_STRIDES = (608, 752)
#: Where the first record's name sits, keyed on header word 3.
#: 24 → the 3-layer 'A' model, 0 → the 8-layer 'E' model.
FIRST_NAME = {24: 28, 0: 908}

CLAIMS = (
    provenance.Claim(
        "bsm.declared_image",
        "DWARF-declared engine/partial/graph records and names tile the image "
        "under the inferred byte-four pointer base, apart from short zero padding.",
        provenance.INF, ("PS2 B2 held BSM population",),
        "Declared record sizes and all stored fields are exposed by walk(); "
        "exactness is checked per image. Axis/flag meanings remain unresolved.",
        "python -m unittest srcsdk.tests.test_bsmwalk",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "bsm.selfdelimiting",
        "A .bsm states no record count; the file ends exactly one stride "
        "after the last record's name, so the record list is recovered by "
        "walking to EOF.",
        provenance.OBS,
        ("PS2 Jul27 Prototype", "PS2 Aug5 Prototype", "PS2 Aug6 Demo"),
        "last_name_offset + stride - 16 == filesize on 96 of 96 files. The "
        "four size classes close exactly: 3 layers -> 1828/1844, 6 -> 4532, "
        "7 -> 5140, 8 -> 5748/6900.",
        "python -m unittest srcsdk.tests.test_bsm",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "bsm.word1_is_not_a_count",
        "Header word 1 is the constant 8 and is NOT the layer count.",
        provenance.OBS,
        ("PS2 Jul27 Prototype", "PS2 Aug5 Prototype", "PS2 Aug6 Demo"),
        "Word 1 is 8 on 96 of 96 files while layer counts are 3, 6, 7 and 8. "
        "It matched the count on the 40 eight-layer files by coincidence.",
        "python -m unittest srcsdk.tests.test_bsm",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "bsm.layers_are_waves",
        "Each layer record opens with a NUL-terminated name that resolves in "
        "the companion .RWS wave dictionary; numeric names are RPM points.",
        provenance.OBS, ("PS2 Aug6 Demo",),
        "COUPECSA.BSM names scbfund/scbreal1/scbreal2 and COUPECSA.RWS holds "
        "exactly those waves; COUPECSE.BSM names scgfund/scgchar/scg2039/"
        "scg3670/scg5733/scgexh1..3 and COUPECSE.RWS holds exactly those.",
        "python -m unittest srcsdk.tests.test_bsm",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "bsm.baked_into_rcx",
        "The payload after the 4-byte version word is embedded verbatim in "
        "RaceCarStreamStructure.mapBSMTrees at offset 3292 of a .rcx.",
        provenance.OBS, ("PS2 Aug6 Demo", "PS2 Retail"),
        "Byte-identical in 14 of 16 comparisons across four cars, two model "
        "slots and two builds; the two exceptions differ by exactly 12 bytes, "
        "each a float scaled by 0.8. Named by the Aug 5 DWARF.",
        "python -m unittest srcsdk.tests.test_bsm",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
)


def _u32(blob, off):
    if off + 4 > len(blob):
        raise OutOfBounds("need 4 bytes at +%d; file is %d bytes"
                          % (off, len(blob)), offset=off, path="bsm")
    return struct.unpack_from("<I", blob, off)[0]


def _name_at(blob, off):
    """The NUL-terminated lowercase wave name at `off`, or None."""
    end = blob.find(b"\x00", off, off + 24)
    if end <= off:
        return None
    raw = blob[off:end]
    if not raw[:1].islower() or not all(
            c < 0x80 and (chr(c).isalnum() or c == 0x5F) for c in raw):
        return None
    return raw.decode("latin1")


class Layer(object):
    """One sound layer: a wave name plus the record that parameterizes it."""

    __slots__ = ("index", "name", "offset", "size", "blob")

    def __init__(self, index, name, offset, size, blob):
        self.index = index
        self.name = name
        self.offset = offset          # of the record, not of the name
        self.size = size
        self.blob = blob

    @property
    def floats(self):
        """The record's leading floats, which carry RPM points and gains.

        Deliberately **not** named individually. The field layout inside a
        record is not established, and inventing names for 150 floats would be
        the kind of confident labeling this project treats as a defect.
        """
        n = min(16, (len(self.blob) - NAME_IN_RECORD) // 4)
        out = []
        for i in range(n):
            v = struct.unpack_from("<f", self.blob, NAME_IN_RECORD + 4 * i)[0]
            out.append(v)
        return out

    def rpm_like(self):
        """Floats that look like engine speeds: 50..20000, non-integral count."""
        return [v for v in self.floats if 50.0 <= v <= 20000.0]

    def __repr__(self):
        return "<Layer %d %s @%d>" % (self.index, self.name, self.offset)


class SoundModel(object):
    """A parsed `.bsm`. Keeps the source bytes; editing is re-encoding."""

    def __init__(self, blob, version, header, layers, stride, first_name):
        self.blob = blob
        self.version = version
        self.header = header          # the six words after the version
        self.layers = layers
        self.stride = stride
        self.first_name = first_name

    @property
    def kind(self):
        """'E' (engine) or 'A' — read from where the first record starts."""
        return "E" if self.first_name == FIRST_NAME[0] else "A"

    @property
    def consumed(self):
        """Where the walk says the file ends. Compare against len(blob)."""
        if not self.layers:
            return 0
        return self.layers[-1].offset + self.stride

    def walk(self):
        """The same bytes as the declared `CSoundCarEngine` image.

        A second, independent reading (module function `walk`); `parse` does
        not depend on it. Raises `WalkError` where the image does not walk.
        """
        return walk(self.blob)

    def _asdict(self):                # for validate.roundtrip structural compare
        return {"version": self.version, "stride": self.stride,
                "layers": [l.name for l in self.layers]}

    def __repr__(self):
        return ("SoundModel(%s, %d layers, stride %d)"
                % (self.kind, len(self.layers), self.stride))


# ---- the declared structure walk (read-only) -------------------------------
#: What a stored pointer is relative to: byte 4, the start of the image that
#: follows the version word. 0 is null.
POINTER_BASE = 4
#: `sizeof` of the three classes, from the August 5 DWARF (decoded).
ENGINE_SIZE = 8
PARTIAL_SIZE = 16
GRAPH_SIZE = 144
#: Floats in `m_XPoints` and in `m_YPoints`: 64 declared bytes / 4 (derived;
#: the store does not keep array bounds).
GRAPH_POINTS = 16
#: Zero padding after a wave name never reaches this many bytes in the corpus
#: (7, 8, or 15 on 703 of 703). A longer run of unclaimed zeros is therefore
#: reported as unread rather than excused as padding.
NAME_PAD_LIMIT = 16


class WalkError(BinaryError):
    """The bytes do not hold a walkable `CSoundCarEngine` image."""


class PartialGraph(object):
    """One `CSoundPartialGraph`: a piecewise curve from one axis to another."""

    __slots__ = ("offset", "next_graph", "x_axis", "y_axis",
                 "points_in_use", "x_points", "y_points")

    def __init__(self, offset, next_graph, x_axis, y_axis, points_in_use,
                 x_points, y_points):
        self.offset = offset                # file offset of the record
        self.next_graph = next_graph        # m_NextGraph as stored (0 = null)
        self.x_axis = x_axis                # m_XAxis; meaning unmeasured
        self.y_axis = y_axis                # m_YAxis; meaning unmeasured
        self.points_in_use = points_in_use  # m_NumPointsInUse, 0..16
        self.x_points = x_points            # all 16 of m_XPoints
        self.y_points = y_points            # all 16 of m_YPoints

    @property
    def points(self):
        """The `(x, y)` pairs in use, in file order."""
        n = self.points_in_use
        return list(zip(self.x_points[:n], self.y_points[:n]))

    def __repr__(self):
        return "<PartialGraph @%d X=%d Y=%d %d point(s)>" % (
            self.offset, self.x_axis, self.y_axis, self.points_in_use)


class EnginePartial(object):
    """One `CSoundEnginePartial`: a wave and the graphs that drive it."""

    __slots__ = ("offset", "wave_name", "name_offset", "flags",
                 "first_graph", "next_partial", "graphs")

    def __init__(self, offset, wave_name, name_offset, flags, first_graph,
                 next_partial, graphs):
        self.offset = offset                # file offset of the record
        self.wave_name = wave_name          # text, or None when m_WaveName is 0
        self.name_offset = name_offset      # file offset of the text, or None
        self.flags = flags                  # m_Flags, as one u32; unmeasured
        self.first_graph = first_graph      # m_FirstGraph as stored
        self.next_partial = next_partial    # m_NextPartial as stored
        self.graphs = graphs

    def __repr__(self):
        return "<EnginePartial @%d %s, %d graph(s)>" % (
            self.offset, self.wave_name or "(no name)", len(self.graphs))


class EngineWalk(object):
    """The result of `walk()`: the image as declared, plus its byte ledger.

    `spans` is every claimed byte range as `(start, end, what)`, sorted.
    `overlaps` and `unread` are what stops the walk from being exact: two
    claims on one byte, and bytes nothing claims that are not short zero
    padding after a name. Both are empty on every held file.
    """

    def __init__(self, size, version, first_partial, wave_dictionary,
                 partials, spans, overlaps, unread, padding):
        self.size = size
        self.version = version
        self.first_partial = first_partial      # m_FirstPartial as stored
        self.wave_dictionary = wave_dictionary  # m_WaveDictionary as stored
        self.partials = partials
        self.spans = spans
        self.overlaps = overlaps                # [(start, end)]
        self.unread = unread                    # [(start, end)]
        self.padding = padding                  # zero bytes excused as padding

    @property
    def graphs(self):
        return [g for p in self.partials for g in p.graphs]

    @property
    def exact(self):
        """Every byte claimed once, or zero padding after a name."""
        return not self.overlaps and not self.unread

    def __repr__(self):
        return "<EngineWalk %d partial(s), %d graph(s), %s>" % (
            len(self.partials), len(self.graphs),
            "exact" if self.exact else "NOT exact")


def walk(blob):
    """Walk a `.bsm` as the `CSoundCarEngine` image the DWARF declares.

    Read-only, and independent of `BsmCodec.parse`, which frames the same
    bytes by measured stride: the two are separate witnesses. Raises
    `WalkError` when a pointer leaves the file, a chain revisits a record, or
    a graph's `m_NumPointsInUse` is outside 0..16. Returns an `EngineWalk`
    whose `exact` says whether the walk accounted for every byte.

    Labels: the layouts are **decoded** from `dwarf1/b2_dwarf.sqlite`; that a
    stored pointer is an offset from byte 4 is **inferred** from the walk
    closing on every held file, not read from the loader.
    """
    size = len(blob)
    if size < POINTER_BASE + ENGINE_SIZE:
        raise WalkError("file is %d bytes; the version word and a "
                        "CSoundCarEngine need %d"
                        % (size, POINTER_BASE + ENGINE_SIZE),
                        offset=0, path="bsm/engine")
    version, first_partial, wave_dictionary = struct.unpack_from(
        "<3I", blob, 0)
    if version != VERSION:
        raise WalkError("unsupported .bsm version %d (only 1 is known)"
                        % version, offset=0, path="bsm/version")
    spans = [(0, POINTER_BASE, "version"),
             (POINTER_BASE, POINTER_BASE + ENGINE_SIZE, "CSoundCarEngine")]

    def resolve(stored, need, what, at):
        if stored == 0:
            return None
        off = stored + POINTER_BASE
        if off + need > size:
            raise WalkError(
                "%s at +%d points to +%d, and %d bytes from there pass the "
                "end of a %d-byte file" % (what, at, off, need, size),
                offset=at, path="bsm/" + what)
        return off

    partials = []
    seen_partials = set()
    at = POINTER_BASE
    off = resolve(first_partial, PARTIAL_SIZE, "m_FirstPartial", at)
    while off is not None:
        if off in seen_partials:
            raise WalkError("the partial chain revisits +%d" % off,
                            offset=off, path="bsm/m_NextPartial")
        seen_partials.add(off)
        name_ptr, flags, first_graph, next_partial = struct.unpack_from(
            "<4I", blob, off)
        spans.append((off, off + PARTIAL_SIZE, "CSoundEnginePartial"))
        name = name_off = None
        if name_ptr:
            name_off = resolve(name_ptr, 1, "m_WaveName", off)
            end = blob.find(b"\x00", name_off)
            if end < 0:
                raise WalkError("the wave name at +%d is not terminated"
                                % name_off, offset=name_off,
                                path="bsm/m_WaveName")
            name = blob[name_off:end].decode("latin1")
            spans.append((name_off, end + 1, "wave name"))
        graphs = []
        seen_graphs = set()
        g = resolve(first_graph, GRAPH_SIZE, "m_FirstGraph", off + 8)
        while g is not None:
            if g in seen_graphs:
                raise WalkError("the graph chain revisits +%d" % g,
                                offset=g, path="bsm/m_NextGraph")
            seen_graphs.add(g)
            next_graph, x_axis, y_axis, in_use = struct.unpack_from(
                "<I3i", blob, g)
            if not 0 <= in_use <= GRAPH_POINTS:
                raise WalkError(
                    "the graph at +%d declares m_NumPointsInUse %d; the "
                    "arrays hold %d" % (g, in_use, GRAPH_POINTS),
                    offset=g + 12, path="bsm/m_NumPointsInUse")
            fmt = "<%df" % GRAPH_POINTS
            xs = struct.unpack_from(fmt, blob, g + 16)
            ys = struct.unpack_from(fmt, blob, g + 16 + 4 * GRAPH_POINTS)
            spans.append((g, g + GRAPH_SIZE, "CSoundPartialGraph"))
            graphs.append(PartialGraph(g, next_graph, x_axis, y_axis,
                                       in_use, xs, ys))
            g = resolve(next_graph, GRAPH_SIZE, "m_NextGraph", g)
        partials.append(EnginePartial(off, name, name_off, flags,
                                      first_graph, next_partial, graphs))
        off = resolve(next_partial, PARTIAL_SIZE, "m_NextPartial", off + 12)

    spans.sort()
    overlaps, unread = [], []
    padding = 0
    pos = 0
    previous = None
    for start, end, what in spans:
        if start < pos:
            overlaps.append((start, min(end, pos)))
        elif start > pos:
            gap = blob[pos:start]
            if (previous == "wave name" and len(gap) < NAME_PAD_LIMIT
                    and not any(bytearray(gap))):
                padding += len(gap)
            else:
                unread.append((pos, start))
        if end > pos:
            pos = end
            previous = what
    if pos < size:
        unread.append((pos, size))
    return EngineWalk(size, version, first_partial, wave_dictionary,
                      partials, spans, overlaps, unread, padding)


@register
class BsmCodec(Codec):
    name = "bsm"
    ext = (".bsm",)
    platform = "ps2"
    schema = "mapBSMTrees"          # the DWARF member that holds the baked copy
    claims = CLAIMS
    # The declared reader does not establish an inverse or writer acceptance.
    round_trip_proven = False

    # -- identification ------------------------------------------------------
    def sniff(self, blob):
        """Version 1, a known first-record offset, and a name where one is due.

        Three agreeing conditions rather than a leading small integer, which is
        not a signature (RF4).
        """
        if len(blob) < 32:
            return False
        if _u32(blob, 0) != VERSION or _u32(blob, 4) != 8:
            return False
        first = FIRST_NAME.get(_u32(blob, 12))
        if first is None or first + 24 > len(blob):
            return False
        return _name_at(blob, first) is not None

    # -- parse ---------------------------------------------------------------
    def parse(self, blob, ctx=None):
        if len(blob) < 32:
            raise OutOfBounds("file is %d bytes; a .bsm header needs 28"
                              % len(blob), offset=0, path="bsm/header")
        version = _u32(blob, 0)
        if version != VERSION:
            raise BinaryError("unsupported .bsm version %d (only 1 is known)"
                              % version, offset=0, path="bsm/version")
        header = [_u32(blob, 4 + 4 * i) for i in range(6)]
        first = FIRST_NAME.get(header[2])
        if first is None:
            raise BinaryError(
                "header word 3 is %d; the first record's offset is only known "
                "for 24 (the 3-layer 'A' model, records at +28) and 0 (the "
                "8-layer 'E' model, records at +908)" % header[2],
                offset=12, path="bsm/first")
        n0 = _name_at(blob, first)
        if n0 is None:
            raise BinaryError(
                "no wave name at +%d, where the first layer record is due"
                % first, offset=first, path="bsm/layer0")

        # The stride is measured, never assumed: it is the gap between the
        # second and third names. With fewer than three layers there is nothing
        # to measure, so the file's own length has to supply it.
        stride = self._measure_stride(blob, first)
        layers = []
        name_off = first
        while True:
            name = _name_at(blob, name_off)
            if name is None:
                break
            rec_off = name_off - NAME_IN_RECORD
            rec = blob[rec_off:rec_off + stride]
            layers.append(Layer(len(layers), name, rec_off, len(rec), rec))
            # The first gap differs from the stride by 8; which way is told by
            # header word 5 (32 → short, 48 → long).
            step = stride + (8 if header[4] == 48 else -8) if not layers[1:] \
                else stride
            nxt = name_off + step
            if nxt + 4 > len(blob):
                break
            name_off = nxt
        return SoundModel(blob, version, header, layers, stride, first)

    def _measure_stride(self, blob, first):
        """Read the stride off the file rather than assuming 608."""
        for cand in KNOWN_STRIDES:
            for delta in (-8, 8):
                a = first + cand + delta
                b = a + cand
                if _name_at(blob, a) and _name_at(blob, b):
                    return cand
        # Two layers or fewer: fall back on the length the file implies.
        for cand in KNOWN_STRIDES:
            if (len(blob) - first + NAME_IN_RECORD) % cand == 0:
                return cand
        return KNOWN_STRIDES[0]

    # -- validate ------------------------------------------------------------
    def validate(self, model, ctx=None):
        c = Checker(self.name)
        c.error(bool(model.layers), "NO_LAYERS",
                "no layer records were recovered", claim="bsm.selfdelimiting")
        c.error(model.consumed == len(model.blob), "NOT_SELF_DELIMITING",
                "the walk consumed %d of %d bytes; the file does not end one "
                "stride after the last layer"
                % (model.consumed, len(model.blob)),
                claim="bsm.selfdelimiting")
        c.error(model.header[0] == 8, "WORD1_NOT_8",
                "header word 1 is %d, not the constant 8 seen on 96 of 96 "
                "files" % model.header[0], claim="bsm.word1_is_not_a_count")
        c.warn(model.stride in KNOWN_STRIDES, "UNSEEN_STRIDE",
               "stride %d is neither 608 nor 752" % model.stride,
               claim="bsm.selfdelimiting")
        c.warn(len(model.layers) != model.header[0], "COUNT_LOOKS_LIKE_WORD1",
               "this file has %d layers and header word 1 is %d -- a "
               "coincidence, not a count field"
               % (len(model.layers), model.header[0]),
               claim="bsm.word1_is_not_a_count")
        named = [l for l in model.layers if l.rpm_like()]
        c.note("RPM_FLOATS",
               "%d of %d layers carry a float in the engine-speed range "
               "(50..20000)" % (len(named), len(model.layers)),
               claim="bsm.layers_are_waves")
        try:
            decoded = model.walk()
        except WalkError as exc:
            c.warn(False, "DECLARED_WALK_FAILED", str(exc))
            c.unmodelled(len(model.blob), "declared image walk failed")
        else:
            if decoded.exact:
                c.count("declared_partials", len(decoded.partials))
                c.count("declared_graphs", len(decoded.graphs))
                c.note("DECLARED_SEMANTICS_OPEN",
                       "Record fields and all point-array values are read; axis "
                       "codes, flags and nonzero wave-dictionary behavior remain "
                       "unresolved.")
            else:
                c.warn(False, "DECLARED_WALK_NONEXACT",
                       "%d overlapping and %d unread ranges" %
                       (len(decoded.overlaps), len(decoded.unread)))
                c.unmodelled(len(model.blob), "declared image walk is nonexact")
        return c.done()

    def spans(self, model, blob, ctx=None):
        """Expose the independent declared reader without enabling writing."""
        led = spans_mod.SpanLedger(len(blob), self.name)
        try:
            decoded = model.walk()
        except WalkError as exc:
            led.carry(0, len(blob), "bsm/declared-walk-failed",
                      detail="Declared walk failed: %s" % exc)
            return led.seal()
        if not decoded.exact:
            led.carry(0, len(blob), "bsm/declared-walk-nonexact",
                      detail="Declared walk nonexact: overlaps=%r unread=%r" %
                      (decoded.overlaps, decoded.unread))
            return led.seal()
        pos = 0
        for index, (start, end, what) in enumerate(decoded.spans):
            if start > pos:
                led.carry(pos, start - pos, "bsm/padding[%d]" % index,
                          reason=spans_mod.PADDING,
                          detail="Short zero padding after a declared wave name")
            led.own(start, end - start, "bsm/declared[%d]/%s" % (index, what),
                    grade=provenance.INF, claim="bsm.declared_image",
                    editability=spans_mod.IMMUTABLE,
                    detail="Decoded field representation; semantic flags/axes "
                           "and writer support remain separate")
            pos = end
        return led.seal()

    # -- outline: what SRC Explorer displays ---------------------------------
    def outline(self, model, ctx=None):
        root = OutlineNode(
            "Engine sound model (%s)" % model.kind, kind=outline_mod.CONTAINER,
            size=len(model.blob), offset=0, grade=provenance.OBS,
            claim="bsm.selfdelimiting",
            detail="%d layers, stride %d, self-delimiting"
                   % (len(model.layers), model.stride),
            fields=[("version", model.version),
                    ("model", "%s -- %s" % (
                        model.kind,
                        "engine, 8 layers typical" if model.kind == "E"
                        else "3 layers")),
                    ("layers", len(model.layers)),
                    ("record stride", "%d bytes (measured, not declared)"
                                      % model.stride),
                    ("layer count field", "none -- the file is self-delimiting; "
                                          "header word 1 is the constant 8"),
                    ("also stored in", "the car's .rcx at mapBSMTrees+%d, "
                                       "minus the version word" % 3292)])
        hdr = OutlineNode("header", kind=outline_mod.CONTAINER, size=model.first_name,
                          offset=0, grade=provenance.OBS,
                          detail="6 words after the version; constant per model kind")
        for i, w in enumerate(model.header):
            hdr.add(OutlineNode("word %d" % (i + 1), kind=outline_mod.LEAF,
                                size=4, offset=4 + 4 * i,
                                grade=provenance.OBS if i in (0, 2, 4)
                                else provenance.INF,
                                detail=self._header_note(i, w)))
        root.add(hdr)
        # The declared interior, where the image walks. Keyed by the name's
        # file offset, which both readings agree on; a file that does not
        # walk keeps the outline it had before 2026-11-12.
        try:
            by_name = dict((p.name_offset, p) for p in walk(model.blob).partials
                           if p.name_offset is not None)
        except BinaryError:
            by_name = {}
        for layer in model.layers:
            root.add(self._layer_node(
                layer, by_name.get(layer.offset + NAME_IN_RECORD)))
        return root

    #: The declared member each of the six header words is (decoded from the
    #: August 5 DWARF, 2026-11-12): `CSoundCarEngine`, then the first
    #: `CSoundEnginePartial`. Words 2, 4, and 6 read "[UNK]" until then.
    HEADER_MEMBERS = (
        "CSoundCarEngine.m_FirstPartial",
        "CSoundCarEngine.m_WaveDictionary",
        "first partial's m_WaveName",
        "first partial's m_Flags",
        "first partial's m_FirstGraph",
        "first partial's m_NextPartial",
    )

    def _header_note(self, i, w):
        # The measured half of each note is kept; the member name is added.
        member = self.HEADER_MEMBERS[i]
        if i == 0:
            return ("%d -- always 8; NOT the layer count: %s, an offset from "
                    "byte 4" % (w, member))
        if i == 2:
            return "%d -- selects the first record's offset (%s): %s" % (
                w, FIRST_NAME.get(w, "?"), member)
        if i == 4:
            if w == 48:
                return ("48 -- lengthens the first gap to stride + 8 "
                        "(4 files): %s" % member)
            if w == 32:
                return ("32 -- first gap is stride - 8, the usual 'A' case: "
                        "%s" % member)
            return ("%d -- 24 on every 'E' model: %s, the nameless first "
                    "partial's graphs follow it directly" % (w, member))
        if i == 1:
            return "%d -- %s; 0 in every held file" % (w, member)
        return "%d -- %s (an offset from byte 4; 0 is null)" % (w, member) \
            if i == 5 else "%d -- %s; meaning unmeasured" % (w, member)

    def _layer_node(self, layer, partial=None):
        rpm = layer.rpm_like()
        if partial is not None:
            interior = ("%d bytes framed by stride; the interior is a "
                        "CSoundEnginePartial and %d CSoundPartialGraph"
                        % (layer.size, len(partial.graphs)))
            declared = [
                ("m_Flags", "%d (meaning unmeasured)" % partial.flags),
                ("graphs", "; ".join(
                    "X=%d Y=%d: %s" % (
                        g.x_axis, g.y_axis,
                        ", ".join("%g->%g" % xy for xy in g.points) or "empty")
                    for g in partial.graphs) or "none")]
        else:
            interior = "%d bytes; interior [UNK]" % layer.size
            declared = []
        node = OutlineNode(
            "layer %d : %s" % (layer.index, layer.name),
            kind=outline_mod.LEAF, size=layer.size, offset=layer.offset,
            grade=provenance.OBS, claim="bsm.layers_are_waves",
            detail=self._role(layer.name)
                   + (" -- %s" % ", ".join("%g" % v for v in rpm[:4])
                      if rpm else ""),
            fields=[("wave", "%s (resolves in the companion .RWS)" % layer.name),
                    ("engine-speed floats",
                     ", ".join("%g" % v for v in rpm[:8]) if rpm else "none"),
                    ("record", interior)] + declared)
        return node

    @staticmethod
    def _role(name):
        """What the layer's suffix says it is. Names are self-describing."""
        tail = name[3:] if len(name) > 3 else name
        if tail.startswith("fund"):
            return "fundamental"
        if tail.startswith("char"):
            return "character"
        if tail.startswith("exh"):
            return "exhaust"
        if tail.startswith("high"):
            return "high band"
        if tail.startswith("real"):
            return "recorded layer"
        if tail.isdigit():
            return "sample at %s rpm" % tail
        return "[UNK] role"
