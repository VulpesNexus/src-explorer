"""
srcsdk.codecs.psswrite — the substituting `.pss` writer.

**Substituting, not generating.** This module re-emits a static world with the
sections the SDK owns written from the model and every other byte carried from
the source. It does not produce a `.pss` from a semantic world; that needs a
DMA-chain encoder, which `model.encoders` grades `ps2-dma-chain` — Category A,
`Missing.VALIDATION`, implemented in `model/tier1.py`, with byte identity to
Criterion's own chain unobtainable. (Until 2026-09-03 this read *"Category C
with byte-exactness `Kind.UNKNOWABLE`"*; the writer landed on 2026-08-13 and
the register lagged it. **Nothing about this module changed** — it still does
not generate.)

The writer is the ownership graph made executable. `PSS_OWNERSHIP_GRAPH.md` §1
assigns every section one of five owners, and `SECTIONS` below is that table as
data — so a section cannot be emitted without declaring who owns it, and the
verifier can check the claim rather than trust it.

    copied      the source bytes, verbatim                -> must be identical
    derived     computed from another section             -> recomputed here
    runtime     a load-time address                       -> base + offset
    authoritative  a typed record the SDK models          -> packed from the model
    regenerated the header's counts and pointers          -> read back from `out`

**Offsets are observed, never predicted.** Every pointer in the emitted header
is `base + (where the bytes actually landed in the output buffer)`, read back
after the sections are placed. That is why `_derive_header` runs last: it cannot
run earlier, because until every section is placed there is nothing to observe.

**Phase 1 preserves placement.** Sections are emitted at their source offsets.
That is not a shortcut, it is the ownership graph applied honestly: the raster
payload and the DMA render payload are *not* header-declared, so this codec
cannot see the internal pointers they carry and must not move them. Semantic
edits to `PSSMaterial`, `RwTexture` and `RwRaster` are fixed-size, so preserving
placement is sufficient for every edit the SDK can currently express. Relocation
is Phase 2 and needs the render payload typed first.
"""
import collections
import struct

from . import pss
from ..validate.framework import Checker


#: One row per section of the emitted file. `owner` is the ownership graph's
#: verdict; `disposition` is what this writer does about it. A section may not
#: be emitted without both — Objective 3, "every emitted section cites its
#: owner" — and `verify()` re-checks the claim against the bytes.
Section = collections.namedtuple(
    "Section", "name owner disposition pointer_off count_off note")

COPIED = "copied"
DERIVED = "derived"
REBUILT = "rebuilt"          # packed from the model (authoritative owner)
REGENERATED = "regenerated"  # the header

#: **The layout law**, in the order this table declares. Emission and
#: verification both use it — but see `LAYOUT_LAW` below, which is the form the
#: verifier actually tests: the law is a **partial order**, and asserting a
#: total one failed on real retail files.
SECTIONS = (
    Section("textures", "authoritative", REBUILT,
            pss.OFF_TEXTURES, pss.OFF_NUM_TEXTURES,
            "RwTexture* array; records and rasters packed from the model"),
    Section("sun_texture", "copied", COPIED,
            pss.OFF_SUN_TEXTURE, None, "a texture reference"),
    Section("alt_sky_texture", "copied", COPIED,
            pss.OFF_ALT_SKY_TEXTURE, None, "a texture reference"),
    Section("materials", "authoritative", REBUILT,
            pss.OFF_MATERIALS, pss.OFF_NUM_MATERIALS,
            "PSSMaterial, layout solved from the file"),
    Section("instances", "copied", COPIED,
            pss.OFF_INSTANCES, pss.OFF_NUM_INSTANCES, "stride 48"),
    Section("lit_instances", "copied", COPIED,
            pss.OFF_LIT_INSTANCES, pss.OFF_NUM_LIT_INSTANCES, ""),
    Section("prop_objects", "copied", COPIED,
            pss.OFF_PROP_OBJECTS, pss.OFF_NUM_PROP_OBJECTS, ""),
    Section("prop_bboxes", "derived", COPIED,
            pss.OFF_PROP_BBOXES, None,
            "derivable from props; carried until props are typed"),
    Section("props", "copied", COPIED, pss.OFF_PROPS, None, ""),
    Section("props_backup", "copied", COPIED,
            pss.OFF_PROPS_BACKUP, None, "Q22 -- derivability open"),
    Section("sky", "copied", COPIED, pss.OFF_SKY, None, ""),
    Section("opaque_backdrops", "copied", COPIED,
            pss.OFF_OPAQUE_BACKDROPS, pss.OFF_NUM_OPAQUE_BACKDROPS, ""),
    Section("trans_backdrops", "copied", COPIED,
            pss.OFF_TRANS_BACKDROPS, pss.OFF_NUM_TRANS_BACKDROPS, ""),
    Section("water", "copied", COPIED,
            pss.OFF_WATER, pss.OFF_NUM_WATER, ""),
    Section("chevrons", "copied", COPIED,
            pss.OFF_CHEVRONS, pss.OFF_NUM_CHEVRONS, ""),
    # **These two were `copied`, "streaming policy unowned -- Category D", and
    # the console refuted it on 2026-08-13.** `PSSStreamLocation` is not a
    # policy: it is the sibling `.psw`'s **unit index**, `(seek, size)` per
    # stream unit, and it agrees with that file's own tiling on 36 of 36 units
    # of `APTS` and is what the streamer reads a unit's extent with. A `.psw`
    # relayout that grew one unit by a sector, shipped with this table carried,
    # loaded the grown unit at its *old* length — the new mesh's bytes were
    # never read — and then sought every later unit 2,048 bytes early, and the
    # track loaded for ever. `PSW_UNIT_RELAYOUT.md` §9a.
    Section("seek_1p", "authoritative", REBUILT, pss.OFF_SEEK_1P, None,
            "PSSStreamLocation[]: the .psw's unit index, packed from the "
            "model"),
    Section("sound_objects", "runtime", DERIVED,
            pss.OFF_SOUND_OBJECTS, pss.OFF_NUM_SOUND_OBJECTS,
            "DEAD: count 0 in 196/196; pointer is a stale end-marker"),
    Section("seek_2p", "authoritative", REBUILT, pss.OFF_SEEK_2P, None,
            "PSSStreamLocation[]: the .p2w's unit index"),
)

BY_NAME = {s.name: s for s in SECTIONS}

#: **Slots whose word may be carried as an opaque value** (2026-11-12,
#: B2X-0010). On the 12 Burnout 2 Xbox MNTL/MNTS files (retail NTSC-U, PAL and
#: the RF 2003-03-28 prototype; forward and reverse) +52 and +432 hold
#: 0x0076C940 / 0x0076A750 (0x0076A740 on the prototype MNTS) where every other
#: file holds a props pointer, and those tracks declare 0 prop objects.
#: `pss._solve_base` sets them aside; this writer copies the word back rather
#: than recomputing a pointer it is not. What the value means is
#: **unmeasured**. A non-pointer word in any other slot is still refused.
CARRIED_NON_POINTERS = frozenset(("props", "props_backup"))

#: **The layout law, measured as a partial order.** Sorting every non-null
#: section pointer in 196 Burnout 2 `.pss` files gives 152 ordered pairs on
#: PS2, and **exactly one of them ever swaps**: `sun_texture` / `alt_sky_texture`.
#: Every other pair holds in every file, so the law is real — but it is a
#: partial order, not a sequence, and an earlier draft of this writer asserted a
#: total order and failed on eight retail files.
#:
#: Two further facts the measurement forced, both of which a total order hides:
#:
#:   * **GameCube is a different law.** `seek_1p`/`seek_2p` come **first**, and
#:     `sound_objects` is last with no `seek_2p` after it. PS2 and Xbox share
#:     one law; GameCube does not. (30 GameCube files, acyclic, no contradictions.)
#:   * **`water` and `trans_backdrops` never co-occur** — 88 files carry
#:     transparent backdrops, 49 carry water, 59 carry neither, **0 carry both**.
#:     Their relative order is therefore *unconstrained by the corpus*, and this
#:     table does not claim one.
LAW_PS2 = ("textures", "materials", "instances", "lit_instances",
           "prop_objects", "prop_bboxes", "props", "props_backup", "sky",
           "opaque_backdrops", "trans_backdrops", "water", "chevrons",
           "seek_1p", "sound_objects", "seek_2p")

LAW_GC = ("seek_1p", "seek_2p", "textures", "materials", "instances",
          "lit_instances", "prop_objects", "prop_bboxes", "props",
          "props_backup", "sky", "opaque_backdrops", "trans_backdrops",
          "water", "chevrons", "sound_objects")

#: The one pair the corpus shows in both orders, and the one pair it never
#: shows together. Neither may be asserted.
UNORDERED_PAIRS = (frozenset(("sun_texture", "alt_sky_texture")),
                   frozenset(("trans_backdrops", "water")))


def law_for(endian):
    """GameCube is big-endian and has its own section order."""
    return LAW_GC if endian == ">" else LAW_PS2



#: Counts the header carries that have no pointer of their own. They are
#: `copied` — nothing in the model can currently change them.
BARE_COUNTS = (
    ("anim_materials", pss.OFF_NUM_ANIM_MATERIALS),
    ("original_hulls", pss.OFF_NUM_ORIGINAL_HULLS),
    ("total_coronas", pss.OFF_TOTAL_CORONAS),
)


class Placement(object):
    """Where one section landed in the emitted file, and who owns it."""

    __slots__ = ("section", "offset", "length", "count", "pointer", "opaque")

    def __init__(self, section, offset, length, count, pointer, opaque=None):
        self.section = section
        self.offset = offset        # observed offset in `out`, or None
        self.length = length
        self.count = count
        self.pointer = pointer      # base + offset, or 0 for an absent section
        #: The source word, carried unchanged, when the slot holds a value the
        #: reader set aside as not a pointer (`CARRIED_NON_POINTERS`).
        self.opaque = opaque

    @property
    def name(self):
        return self.section.name

    @property
    def owner(self):
        return self.section.owner

    def __repr__(self):
        return "<%s %s @%s len=%s>" % (self.name, self.owner,
                                       self.offset, self.length)


class Plan(object):
    """The emission plan: one `Placement` per section, in layout-law order."""

    def __init__(self, base, size, endian, placements):
        self.base = base
        self.size = size
        self.endian = endian
        self.placements = placements

    def present(self):
        return [p for p in self.placements if p.offset is not None]

    def by_name(self, name):
        for p in self.placements:
            if p.name == name:
                return p
        return None


class NotWritable(ValueError):
    """The source file cannot be substituted into — with the reason."""


# ---- planning --------------------------------------------------------------

def plan(world):
    """Resolve every section to a file offset, in layout-law order.

    Reading the source header is how the *source* layout is learned; it is not
    how the *emitted* pointers are computed. Those come from `_derive_header`,
    after emission, from the bytes themselves.
    """
    if world.base is None:
        raise NotWritable(
            "the load base is unsolved (%s), so no pointer in this file can be "
            "recomputed" % (world.base_reason or "no reason recorded"))
    blob, e, size = world.blob, world.endian, len(world.blob)
    u32 = lambda o: struct.unpack_from(e + "I", blob, o)[0]
    i32 = lambda o: struct.unpack_from(e + "i", blob, o)[0]

    marks = []
    for s in SECTIONS:
        ptr = u32(s.pointer_off)
        count = i32(s.count_off) if s.count_off is not None else None
        off = world.offset_of(ptr) if ptr else None
        opaque = None
        if ptr and off is None:
            if (s.name in CARRIED_NON_POINTERS and getattr(
                    world, "non_pointers", {}).get(s.pointer_off) == ptr):
                opaque = ptr
            else:
                raise NotWritable(
                    "section %r points at %#x, which does not resolve inside "
                    "this file at base %#x" % (s.name, ptr, world.base))
        marks.append((s, off, count, ptr, opaque))

    # Extents come from adjacency over the *distinct* offsets present, which is
    # the only thing the header licenses: a section's length is the distance to
    # the next section that starts after it.
    starts = sorted({o for _, o, _, _, _ in marks if o is not None})
    nxt = {}
    for i, o in enumerate(starts):
        nxt[o] = starts[i + 1] if i + 1 < len(starts) else size

    placements = []
    for s, off, count, ptr, opaque in marks:
        length = (nxt[off] - off) if off is not None else 0
        placements.append(Placement(s, off, length, count, ptr, opaque))
    return Plan(world.base, size, e, placements)


# ---- record packing --------------------------------------------------------

def _pack_material(out, m, layout, e):
    """`PSSMaterial` from the model. Fields the file leaves for load time --
    `mpVUCode`, `mnVifOffset`, `mUpdateFunction`, `mMatSetupFunction` — are
    **not** written: they are zero in every shipped file and are filled by
    `CStaticWorld::FixupPSSBuffer`, so writing them would be this module
    inventing runtime state."""
    r = m.offset
    struct.pack_into(e + "Q", out, r, m.alpha1)
    struct.pack_into(e + "I", out, r + 8, m.test1)
    struct.pack_into(e + "I", out, r + layout.properties, m.properties)
    struct.pack_into(e + "I", out, r + layout.texture, m.texture)
    struct.pack_into(e + "2f", out, r + layout.specularity,
                     m.specularity, m.glossiness)
    out[r + layout.num_textures] = m.num_textures & 0xFF
    struct.pack_into(e + "f", out, r + layout.anim_rate, m.anim_rate)


def _pack_texture(out, t, e):
    """`RwTexture`: raster pointer, 32-byte name, 32-byte mask, filter, refs.

    The name is the texture's **logical identity** (`texture-identity-portable`)
    and is written null-padded to exactly 32 bytes. One that does not fit, or
    is not ASCII, is refused: until 2026-12-24 it was cut to 31 bytes and its
    letters replaced by `?`. No name or mask in the 591 static worlds held is
    longer than 22 bytes or holds anything but ASCII."""
    struct.pack_into(e + "I", out, t.offset, t.raster_pointer)
    for off, what, text in ((16, "name", t.name), (48, "mask", t.mask)):
        try:
            raw = (text or "").encode("ascii")
        except UnicodeEncodeError:
            raise NotWritable("texture %d: the %s %r is not ASCII"
                              % (t.index, what, text))
        if len(raw) > 31:
            raise NotWritable("texture %d: the %s %r is %d bytes, and the field "
                              "holds 31" % (t.index, what, text, len(raw)))
        out[t.offset + off:t.offset + off + 32] = raw.ljust(32, b"\x00")
    struct.pack_into(e + "2I", out, t.offset + 80,
                     t.filter_addressing, t.ref_count)


def _pack_raster(out, r, e):
    """`RwRaster`: width/height/depth/stride, and the pixel pointer **written
    back to the slot it was read from**.

    The pixel payload itself is carried — it is 65–70% of the file and
    `model.pixels` round-trips it byte-exact, so re-encoding unchanged pixels
    would risk a difference to prove nothing.

    **The pointer's slot is platform-dependent and the model flattens it.**
    `Raster.pixels_pointer` holds the resolved pointer wherever the parser found
    it: the PS2 members at +4/+8, or a native extension past the 52-byte record
    (GameCube +76/+80, Xbox +84) where the PS2 members are genuinely zero. The
    parser records which by setting `gx_format` or `dxt_format`, so the writer
    can restore the pointer to its own slot rather than to PS2's — which is
    what a first attempt did, corrupting 640 bytes per GameCube file.

    **The format words are not written.** Xbox's `dxt_format` is one byte
    extracted from a 32-bit word (`(word >> 8) & 0xFF`); the model does not keep
    the other 24 bits, so writing the word back would mean inventing them. Both
    format words are therefore `copied`, like `mpVUCode` in a material — the
    writer declines to author a field it cannot restore faithfully.
    """
    struct.pack_into(e + "4i", out, r.offset + 12,
                     r.width, r.height, r.depth, r.stride)
    if r.gx_format is not None:
        struct.pack_into(e + "I", out, r.offset + pss.GC_EXT_PALETTE,
                         r.palette_pointer or 0)
        struct.pack_into(e + "I", out, r.offset + pss.GC_EXT_PIXELS,
                         r.pixels_pointer or 0)
    elif r.dxt_format is not None:
        struct.pack_into(e + "I", out, r.offset + pss.XB_EXT_PIXELS,
                         r.pixels_pointer or 0)
    else:
        struct.pack_into(e + "2I", out, r.offset + 4,
                         r.pixels_pointer or 0, r.palette_pointer or 0)


# ---- the header, last ------------------------------------------------------

def _write_table(out, world, plan_, name, table):
    """One `PSSStreamLocation[]` into `out`, in place. The only writer of that
    record's layout, so a caller splicing and a caller re-emitting cannot
    disagree about it."""
    p = plan_.by_name(name)
    if p is None or p.offset is None or not table:
        return 0
    need = len(table) * pss.STREAM_LOCATION_SIZE
    if need > p.length:
        raise NotWritable(
            "%s holds %d records (%d bytes) and the source gave that section "
            "%d" % (name, len(table), need, p.length))
    declared = max(world.counts.get("original_hulls", 0), 0)
    if declared and len(table) != declared:
        raise NotWritable(
            "%s has %d records and mnNumOriginalHulls is %d; the streamer "
            "indexes this table by unit, so a short one seeks off the end of "
            "it" % (name, len(table), declared))
    for i, (seek, size) in enumerate(table):
        struct.pack_into(plan_.endian + "2I", out,
                         p.offset + i * pss.STREAM_LOCATION_SIZE,
                         int(seek) & 0xFFFFFFFF, int(size) & 0xFFFFFFFF)
    return len(table)


def _pack_stream_tables(out, world, plan_):
    """`PSSStreamLocation[]` from the model — the sibling world's unit index.

    Fixed size: the record count is `mnNumOriginalHulls`, which a relayout does
    not change, so this stays inside the placement the source gave it and the
    file's length is untouched. **Writing a shorter table than the header
    declares is refused rather than padded** — a streamer reading past the
    records it was given would seek into whatever follows.
    """
    _write_table(out, world, plan_, "seek_1p", world.stream_1p)
    _write_table(out, world, plan_, "seek_2p", world.stream_2p)


def table_name(two_player):
    """Which of the two indexes describes a `.psw` (1P) or a `.p2w` (2P)."""
    return "seek_2p" if two_player else "seek_1p"


def apply_stream_table(blob, world, table, two_player=False):
    """Splice one unit index into a `.pss`, carrying every other byte.

    **The composing form.** A `.pss` can be edited by two unrelated
    subsystems in one import — a repainted texture and a relayout's new unit
    extents — and each used to want to own the write. They are disjoint byte
    ranges, so both are splices on one buffer here and neither can discard the
    other. Same argument, and the same failure, as `_world_blobs` composing
    collision and world geometry into one `.psw`.
    """
    plan_ = plan(world)
    name = table_name(two_player)
    if plan_.by_name(name) is None or plan_.by_name(name).offset is None:
        raise NotWritable("this .pss declares no %s table, so the sibling "
                          "world's unit index cannot be written" % name)
    out = bytearray(blob)
    written = _write_table(out, world, plan_, name, table)
    if not written:
        raise NotWritable("no unit index was supplied for %s" % name)
    return bytes(out)


#: **What a placed prop's 64 bytes hold, and what a writer may do with each.**
#: Every one of `B2PropObject`'s eight members has a row — the Aug 5 2002
#: DWARF declares all eight and none is padding — so the record is accounted
#: for and a field cannot be quietly skipped. `PROP_REFUSALS` carries the
#: reason for every row this table does not license.
#:
#: The three basis vectors and the position are one editable unit called
#: `transform`, because they are one gesture: a user drags a prop and all four
#: rows change together, and licensing them separately would invite writing a
#: position without the rotation it was measured against.
PROP_EDITABLE_FIELDS = {
    "transform": "mRight/mUp/mAt/mPos -- the placement's 3x4 basis and "
                 "position. Authored: the file's copy is what the engine "
                 "loads (byte-identical at load, measured on the console "
                 "2026-08-14) and what mpPropsBackup restores from",
}

#: What the prop writer refuses, and **why**. `semantic` means writing it would
#: contradict something else the file states; `derived` means the value is a
#: restatement of a fact the file already carries somewhere else, so authoring
#: it here would create a second source of truth; `runtime` means the engine
#: owns it once the world is loaded.
#:
#: **Keeping these three apart is the deliverable.** They have different
#: futures: a `derived` field becomes writable the day its source does, a
#: `semantic` one needs a relayout, and a `runtime` one never becomes writable
#: at all. Collapsing them into "not supported" would hide which is which.
PROP_REFUSALS = {
    "mnPropObjectID": (
        "derived",
        "the record restates which mpProps[] slot it was found in -- it "
        "equals that index on 2,441 of 2,441 corpus placements -- so it is "
        "written from the walk and can never be authored independently"),
    "mnPropLTMArrayIndex": (
        "derived",
        "the record restates its own position in its hull's run, exact on "
        "2,441 of 2,441. Same argument as mnPropObjectID"),
    "mMatrixFlagsDONOTTOUCH": (
        "runtime",
        "RenderWare's matrix type word, 0x00020003 on 2,441 of 2,441. It "
        "claims orthonormality the scaled bases do not have, so it is a "
        "statement to the engine about what it may skip rather than a "
        "description of the data. The member name is Criterion's instruction"),
    "mrCollisionWorldIntensity": (
        "runtime",
        "how hard the world reacts when this prop is hit. Seven values, and "
        "it varies between placements of one prop type -- so it is authored "
        "per placement and it is NOT the transform. It is carried verbatim "
        "and exposed read-only: nothing in the SDK models what the numbers "
        "mean, and a writer for a field nobody has interpreted would be "
        "offering a slider with no units"),
    "count": (
        "semantic",
        "PSSInstanceInfo.mnNumLTMs sizes a run that tiles into the next one "
        "-- ltm[k+1] == ltm[k] + (count[k]+1)*64 -- so adding or removing a "
        "placement moves every later run and relayouts the array"),
}


class PropNotWritable(NotWritable):
    """A prop placement the writer will not author, with the reason.

    `kind` is the `PROP_REFUSALS` grade — `semantic`, `derived` or `runtime`
    -- carried as an attribute rather than folded into the message, because a
    caller shows the three differently and `model.registry` grades them
    differently too.
    """

    def __init__(self, message, kind="semantic", path=""):
        self.kind = kind
        self.path = path
        super(PropNotWritable, self).__init__(
            "%s%s" % (message, (" [%s]" % path) if path else ""))


def prop_refusal_for(placement, transform):
    """`(field, kind, reason)` for why this edit is refused, or None.

    Checked **before** any splice, so a refused edit leaves the file
    byte-identical rather than half-written — the rule `codecs.sgd` and
    `codecs.pswwrite` already follow.
    """
    if placement.backup_offset is None:
        return ("mpPropsBackup", "semantic",
                "this .pss states no backup copy of this placement, and the "
                "engine restores a knocked-over prop from mpPropsBackup -- "
                "writing only the live array would be undone by the first "
                "reset")
    if transform is None or len(transform) != 12:
        return ("transform", "semantic",
                "a placement is a 3x4 row-major basis and position; %s values "
                "is not one" % ("no" if transform is None else
                                str(len(transform))))
    if not all(isinstance(v, (int, float)) and v == v and
               abs(v) != float("inf") for v in transform):
        return ("transform", "semantic",
                "a placement's twelve values must all be finite numbers")
    return None


def apply_prop(blob, world, placement, transform):
    """Splice one prop placement's transform into a `.pss`. Returns bytes.

    **Both arrays, always.** The transform is written into `mpProps` *and*
    `mpPropsBackup`, because the console showed the engine mutating the first
    and restoring from the second, and the file holds them at different
    addresses on 26 of 30 retail tracks. Writing one is not a smaller edit, it
    is a wrong one: the prop would sit where the user put it until the first
    time anything reset it.

    **Twelve floats, and nothing else in the 64 bytes moves.** The flags word,
    the collision intensity and the two identity fields are left exactly as the
    source states them — see `PROP_REFUSALS` for why each — so the edit is at
    most 48 bytes in two places and every other byte of the file is carried.

    **Only the components that moved are written, and that is not an
    optimization.** `transform` arrives from the bundle rounded to the display
    quantum, and the record holds the file's own float32 values; writing all
    twelve unconditionally re-quantizes the eleven the user never touched, so
    a one-axis drag came out as **26 differing bytes** instead of 8. That is a
    quantization pass with an edit attached — the same failure the identity
    property exists to catch, arriving through the writer instead of through
    the diff. A component within the display quantum of the source keeps the
    source's exact bits.

    Composes with the other `.pss` splices (textures, the unit index) because
    all of them are disjoint byte ranges on one buffer.
    """
    refusal = prop_refusal_for(placement, transform)
    if refusal is not None:
        field, kind, why = refusal
        raise PropNotWritable("%s: %s" % (field, why), kind=kind,
                              path="pss/props/%s" % field)
    values = _prop_values(placement.transform, transform)
    e = world.endian
    out = bytearray(blob)
    for base in (placement.offset, placement.backup_offset):
        if base + pss.PROP_OBJECT_SIZE > len(out):
            raise PropNotWritable(
                "this placement's record runs past the end of the file",
                kind="semantic", path="pss/props")
        # Row-major 3x4 into the four quadwords, leaving each quadword's
        # fourth slot — flags, intensity, id, array index — untouched.
        for row, off in enumerate((pss.OFF_PROP_RIGHT, pss.OFF_PROP_UP,
                                   pss.OFF_PROP_AT, pss.OFF_PROP_POS)):
            struct.pack_into(e + "3f", out, base + off,
                             *values[row * 3:row * 3 + 3])
    return bytes(out)


#: The quantum the bundle states a placement to. `trackexport._PLACES` rounds
#: to four decimals, so anything closer than half of that is the same number
#: written two ways rather than an edit. Restated here as a *tolerance* and not
#: imported, because this is the writer's own question — "did this component
#: move?" — and it must stay answerable if the display precision changes.
PROP_EPSILON = 5e-5


def _prop_values(source, edited):
    """The twelve floats to write: the edit where it moved, the file elsewhere.

    Returns Python floats. The comparison is absolute rather than relative
    because a placement's components are world coordinates and basis terms in
    the same array, and a relative epsilon on a basis term near zero would call
    every one of them moved.
    """
    out = []
    for was, now in zip(source, edited):
        out.append(float(was) if abs(float(now) - float(was)) <= PROP_EPSILON
                   else float(now))
    return out


def _derive_header(out, world, plan_):
    """Write the 448-byte header from what is *in* `out`.

    Runs last, and could not run earlier: every pointer it writes is
    `base + observed offset`, and an offset is only observable once the section
    is placed. Nothing here is copied from the source header except the version
    word and the counts no model can change.
    """
    e = plan_.endian
    struct.pack_into(e + "I", out, pss.OFF_VERSION, world.version)

    for p in plan_.placements:
        s = p.section
        if s.count_off is not None:
            count = 0 if p.offset is None else (p.count or 0)
            if s.name == "textures":
                count = len(world.rw_textures) or count
            elif s.name == "materials":
                count = len(world.materials) or count
            elif s.name == "sound_objects":
                # DEAD: 0 in 196 of 196 files, every platform, every revision.
                count = 0
            struct.pack_into(e + "i", out, s.count_off, count)
        # **The zero-count law**: count == 0 implies a null pointer, measured
        # over 369 instances with one exception — `sound_objects`, whose
        # pointer is a stale end-marker and is preserved as the file had it.
        pointer = 0 if p.offset is None else (plan_.base + p.offset)
        if p.opaque is not None:
            pointer = p.opaque           # not a pointer: carried (B2X-0010)
        struct.pack_into(e + "I", out, s.pointer_off, pointer)

    # Counts with no section of their own: carried, because nothing in the
    # model can change them yet.
    src = world.blob
    for _, off in BARE_COUNTS:
        struct.pack_into(e + "i", out, off,
                         struct.unpack_from(e + "i", src, off)[0])
    # Weather / sun / light: `PSSSceneInformation[3]` plus the scalars after
    # it. Owned and typed, but the model keeps them as read, so they are copied
    # from the source header rather than round-tripped through floats.
    out[pss.OFF_WEATHER:pss.OFF_PROPS_BACKUP] = \
        src[pss.OFF_WEATHER:pss.OFF_PROPS_BACKUP]


# ---- emit ------------------------------------------------------------------

def emit(world, plan_=None):
    """Re-emit the static world. Returns bytes the same length as the source.

    Order of operations is the dependency graph's topological sort
    (`PSS_DEPENDENCY_GRAPH.md` §4): payload, rasters, textures, materials,
    carried sections, then the header.
    """
    if plan_ is None:
        plan_ = plan(world)
    out = bytearray(world.blob)          # everything `copied`, by construction

    for t in world.rw_textures:          # rasters before the textures that
        if t.raster is not None:         # point at them
            _pack_raster(out, t.raster, plan_.endian)
    for t in world.rw_textures:
        _pack_texture(out, t, plan_.endian)

    layout = world.material_layout or pss.MATERIAL_PS2
    for m in world.materials:
        _pack_material(out, m, layout, plan_.endian)

    _pack_stream_tables(out, world, plan_)

    _derive_header(out, world, plan_)    # last, always
    return bytes(out)


# ---- verification, before optimization -------------------------------------

def verify(world, out, plan_=None):
    """Seven checks, in the order a failure is cheapest to diagnose.

    Objective 4. Each is an invariant the ownership graph asserts, re-tested
    against the emitted bytes rather than assumed from the code that wrote
    them.
    """
    c = Checker("psswrite")
    if plan_ is None:
        plan_ = plan(world)
    e, base, src = plan_.endian, plan_.base, world.blob

    # 1 — size. A substituting writer never changes the file's length.
    c.error(len(out) == len(src), "SIZE_CHANGED",
            "emitted %d bytes from a %d-byte source" % (len(out), len(src)))
    if len(out) != len(src):
        return c.done()

    # 2 — section ordering, tested pairwise against the measured partial
    # order. A pair the corpus never constrains is not asserted here; that is
    # the difference between checking the law and inventing one.
    law = law_for(e)
    rank = {n: i for i, n in enumerate(law)}
    placed = sorted(plan_.present(), key=lambda p: p.offset)
    violations = []
    for i in range(len(placed)):
        for j in range(i + 1, len(placed)):
            a, b = placed[i].name, placed[j].name
            if frozenset((a, b)) in UNORDERED_PAIRS:
                continue
            if a in rank and b in rank and rank[a] > rank[b]:
                violations.append((a, b))
    c.error(not violations, "LAYOUT_LAW",
            "emitted sections violate the measured order: %s" % (violations,))

    # 3 — pointer consistency: every header pointer resolves inside the file.
    # A slot the plan carries as an opaque word is checked for identity with
    # the source instead: it is not a pointer, so "resolves" does not apply.
    opaque = {p.name: p.opaque for p in plan_.placements
              if p.opaque is not None}
    bad = []
    for s in SECTIONS:
        ptr = struct.unpack_from(e + "I", out, s.pointer_off)[0]
        if s.name in opaque:
            if ptr != opaque[s.name]:
                bad.append((s.name, ptr))
            continue
        if ptr and not (0 <= ptr - base < len(out)):
            bad.append((s.name, ptr))
    c.error(not bad, "POINTER_UNRESOLVED",
            "header pointers that do not address this file: %s" % (bad,))

    # 4 — relocation invariant: pointer == base + observed offset.
    drift = []
    for p in plan_.present():
        ptr = struct.unpack_from(e + "I", out, p.section.pointer_off)[0]
        if ptr != base + p.offset:
            drift.append((p.name, ptr, base + p.offset))
    c.error(not drift, "RELOCATION_DRIFT",
            "pointers that are not base+offset: %s" % (drift,))

    # 5 — solve_base() round-trip: the independent oracle agrees.
    got, why = pss._solve_base(out, e)
    c.error(got == base, "BASE_ROUNDTRIP",
            "_solve_base() returns %s on the emitted file, not %#x (%s)"
            % (("%#x" % got) if got else None, base, why))

    # 6 — raster ownership: every raster still resolves, and its pixels do.
    lost = 0
    for t in world.rw_textures:
        r = t.raster
        if r is None:
            continue
        if not (0 <= r.offset + pss.RASTER_SIZE <= len(out)):
            lost += 1
            continue
        px, pal = struct.unpack_from(e + "2I", out, r.offset + 4)
        if px and not (0 <= px - base < len(out)):
            lost += 1
    c.error(lost == 0, "RASTER_LOST",
            "%d rasters no longer resolve in the emitted file" % lost)

    # 7 — copied byte identity: a `copied` section is identical, or it is not
    # copied. This is the check that keeps the ownership graph honest.
    diffs = []
    for p in plan_.present():
        if p.section.disposition != COPIED or not p.length:
            continue
        a, b = src[p.offset:p.offset + p.length], out[p.offset:p.offset + p.length]
        if a != b:
            diffs.append((p.name, p.length))
    c.error(not diffs, "COPIED_MODIFIED",
            "sections declared `copied` differ from the source: %s" % (diffs,))
    return c.done()


# ---- the round trip, after verification ------------------------------------

#: What the re-parse compares, and the code it reports when the comparison
#: fails. One row per fact the *writer* claims to have placed, because a round
#: trip that checked something the writer never wrote would be measuring the
#: parser instead.
#:
#: **`verify()` is not this check and cannot be.** It reads the emitted bytes
#: with `struct.unpack_from` at offsets it computes itself, which is the writer
#: asking the writer. Measured 2026-09-03 on `APTL.PSS`: a texture whose
#: `raster_pointer` was moved outside the file passes **all seven** of
#: `verify()`'s invariants — `ok=True`, no error — and re-parses with **159 of
#: 160** textures carrying a raster where the source had 160 of 160. The lost
#: raster is invisible to every check that does not use the reader.
ROUNDTRIP_CHECKS = (
    ("ROUNDTRIP_UNREADABLE", "the emitted file does not parse at all"),
    ("ROUNDTRIP_BASE", "_solve_base() disagrees with the model's load base"),
    ("ROUNDTRIP_MATERIAL_LAYOUT",
     "the emitted materials solve a different PSSMaterial layout, so every "
     "record would be read at the wrong stride"),
    ("ROUNDTRIP_MATERIAL_COUNT", "a material did not read back"),
    ("ROUNDTRIP_TEXTURE_COUNT", "a texture did not read back"),
    ("ROUNDTRIP_TEXTURE_FIELD", "a texture's own fields changed on the way "
                                "through the reader"),
    ("ROUNDTRIP_RASTER_LOST", "a texture that had a raster no longer resolves "
                              "one"),
    ("ROUNDTRIP_STREAM_TABLE", "a PSSStreamLocation[] did not read back"),
)


def round_trip(world, out, ctx=None):
    """Re-parse `out` with this format's own reader and compare it to `world`.

    **The rule this exists for: SRC must understand its own output.** Every
    other check in this module inspects the emitted bytes with the writer's own
    idea of where things are; this one hands them to `PssCodec.parse` and asks
    what comes back. The two are not interchangeable — see `ROUNDTRIP_CHECKS`
    for the measured case where `verify()` is clean and the reader has lost a
    raster.

    Returns a `Report`. Compares only what `SECTIONS` marks `REBUILT`: the
    textures and their rasters, the materials, and the two stream tables. A
    `copied` section is already held to byte identity by `verify()` check 7,
    and asserting anything further about it here would be testing the parser.
    """
    c = Checker("psswrite/round_trip")
    try:
        back = pss.PssCodec().parse(out, ctx)
    except Exception as exc:                                # noqa: BLE001
        c.error(False, "ROUNDTRIP_UNREADABLE",
                "the emitted .pss does not parse: %s: %s"
                % (type(exc).__name__, exc))
        return c.done()

    c.error(back.base == world.base, "ROUNDTRIP_BASE",
            "the emitted file solves base %s and the model was written at %s "
            "(%s)" % (back.base, world.base, back.base_reason))
    if back.base is None:
        return c.done()                     # nothing below can be read

    # The layout solver reads the material texture pointers to decide the
    # record stride. A material edit can flip its verdict, and then every
    # material in the file is read at the wrong offset — silently, because a
    # wrong stride still unpacks floats.
    if world.materials:
        c.error(back.material_layout == world.material_layout,
                "ROUNDTRIP_MATERIAL_LAYOUT",
                "the emitted materials solve %r (score %d) and the model was "
                "written as %r"
                % (getattr(back.material_layout, "name", back.material_layout),
                   back.material_layout_score,
                   getattr(world.material_layout, "name",
                           world.material_layout)))
    c.error(len(back.materials) == len(world.materials),
            "ROUNDTRIP_MATERIAL_COUNT",
            "%d of %d materials read back"
            % (len(back.materials), len(world.materials)))
    c.error(len(back.rw_textures) == len(world.rw_textures),
            "ROUNDTRIP_TEXTURE_COUNT",
            "%d of %d textures read back"
            % (len(back.rw_textures), len(world.rw_textures)))

    fields, lost = [], []
    for a, b in zip(world.rw_textures, back.rw_textures):
        # The name is the texture's logical identity, so it is the field a
        # round trip has to prove.
        if (a.name or "") != (b.name or "") \
                or (a.mask or "") != (b.mask or "") \
                or a.filter_addressing != b.filter_addressing \
                or a.ref_count != b.ref_count:
            fields.append(a.index)
        if a.raster is not None and b.raster is None:
            lost.append(a.index)
    c.error(not fields, "ROUNDTRIP_TEXTURE_FIELD",
            "%d texture(s) read back with different fields: %s"
            % (len(fields), fields[:8]))
    c.error(not lost, "ROUNDTRIP_RASTER_LOST",
            "%d texture(s) had a raster and no longer resolve one: %s"
            % (len(lost), lost[:8]))

    for name, want, got in (("seek_1p", world.stream_1p, back.stream_1p),
                            ("seek_2p", world.stream_2p, back.stream_2p)):
        if not want:                        # not written, so not claimed
            continue
        c.error(list(want) == list(got), "ROUNDTRIP_STREAM_TABLE",
                "%s was written with %d record(s) and reads back as %d"
                % (name, len(want), len(got)))
    return c.done()


def build(world, ctx=None):
    """The entry point `PssCodec.build()` delegates to. **Refuses rather than
    returning bytes this codec's own reader would not accept.**

    Three gates, cheapest first, and none of them existed before 2026-09-03 --
    `build()` was `plan()` then `emit()` and returned whatever came out:

      1. `verify()` — the seven ownership invariants. The function had been
         written and tested (`test_pss_build.test_verifier_passes_on_every_
         emitted_file`) and **`build()` never called it**, so its seven checks
         could not refuse anything a caller actually asked for. Measured
         2026-09-03: a raster whose `pixels_pointer` was moved outside the file
         emitted cleanly and `verify()` reported `RASTER_LOST` on bytes
         `build()` had already handed back.
      2. `round_trip()` — the emitted bytes through `PssCodec.parse`. This is
         the gate `verify()` cannot be; see `ROUNDTRIP_CHECKS`.
      3. the refusal itself, naming every failing code.

    Cost, measured 2026-09-03 as an A/B against the pre-change `build()`
    (`plan()` then `emit()`), over **all 15 forward Burnout 2 PS2 static
    worlds** — 3.6-7.7 MB each, best of five runs, Python 3.14:

        before   42.68 ms total    1.82-4.33 ms per file
        after   111.16 ms total    4.74-12.01 ms per file      2.60x

    Per-file worst case is 12 ms on `P2P1` (7.7 MB). The parse is the bulk of
    it (2.67-3.92 ms against `emit()`'s 1.95-3.28 on the four worlds timed
    separately); `verify()` is 0.11-0.51 ms. **This is reported rather than
    absorbed** — a writer that got slower without saying so is a writer nobody
    can budget for. `.pss` builds are per-file and not per-record, and
    `trackimport` calls this at most once per track file, so 12 ms is paid once
    per import and the check belongs here. The place it would not belong is
    inside `_pack_material` or `_pack_texture`, which run once per record --
    thousands of times per file.
    """
    p = plan(world)
    out = emit(world, p)
    # Named separately so the refusal says which gate refused: they fail for
    # different reasons and a reader fixing one needs to know which.
    failed = []
    for gate, report in (("verifier", verify(world, out, p)),
                         ("re-parse", round_trip(world, out, ctx))):
        for i in report.errors():
            failed.append((gate, i))
    if failed:
        gates = sorted({g for g, _ in failed})
        raise NotWritable(
            "the emitted .pss failed its own %s: %s"
            % (" and ".join(gates),
               "; ".join("%s -- %s" % (i.code, i.message) for _, i in failed)))
    return out


# ---------------------------------------------------------------------------
# The world environment: lighting, fog and the sun.
#
# **A fixed-size header block, so authoring it is a splice and there is nothing
# to relayout.** `PSSSceneInformation[3]` sits at offset 112 and the sun and
# light words at 400..427, all inside the 448-byte `PSSStaticWorld` every
# static world begins with. That is why this is a maker and not merely an
# editor: a track with no environment authored has the block anyway, and
# writing it is the whole job.
#
# `PSSSceneInformation` is 96 bytes and the census of all 90 shipped records
# -- 30 worlds times three weather states — reads:
#
#     +0   RwRGBAReal   ambient        alpha -1 on 90 of 90
#     +16  RwRGBAReal   directional    alpha -1 on 90 of 90
#     +32  RwRGBAReal   specular       alpha  0 on 90 of 90
#     +48  RwRGBA       fog color     a byte quad, alpha 255 on 90 of 90
#     +52  RwRGBA       sky darkener   23 distinct quads over the 90 records
#     +56  float        fog start      0 on 66, 100 on 20, 15 on 2
#     +60  float        fog end        21 distinct values, 533 to 2666
#     +64  RwV4d        sun corona color   19 distinct over the 90 records
#     +80  RwInt32      draw sun
#     +84  RwInt32      draw coronas
#     +88  mlPadding    declared padding, zero on 90 of 90
#
# **Every byte of this record is now named, and the names are Criterion's.**
# `PSSSceneInformation` is 96 bytes with eleven members in the August 5 DWARF:
# `mAmbientLightColour`, `mDirectionalLightColour`, `mSpecularColour`,
# `mFogColour`, `mSkyDarkener`, `mrFogStartDistance`, `mrFogEndDistance`,
# `mSunCoronaColour`, `mbDrawSun`, `mbDrawCoronas`, `mlPadding`. The three
# spans this module used to carry as unread — +52, +64..+79 and +88..+95 --
# were never anonymous; nothing had looked them up.
#
# **`state_weight` is retired, and it was a misreading.** It named +76 as a
# float of its own on the evidence that it reads 1.0 in weather state 0 and 0.0
# in states 1 and 2. It does, but +76 is the fourth lane of the `RwV4d` at +64:
# it is `mSunCoronaColour.w`, and writing it alone was writing an alpha under
# another name. Nothing outside this table ever referenced it, so it is removed
# rather than aliased — an alias would let two rows write one span.
#
# `mlPadding` is deliberately absent from the schema below. It is the one span
# here that is padding *by declaration* rather than by observation, and a
# member with no row cannot be written by name.
SCENE_AMBIENT = 0
SCENE_DIRECTIONAL = 16
SCENE_SPECULAR = 32
SCENE_FOG_COLOUR = 48
SCENE_SKY_DARKENER = 52
SCENE_FOG_START = 56
SCENE_FOG_END = 60
SCENE_SUN_CORONA_COLOUR = 64
SCENE_DRAW_SUN = 80
SCENE_DRAW_CORONAS = 84
SCENE_PADDING = 88

#: `field -> (offset, struct code, arity)`. The single statement of where an
#: environment field lives, so the writer cannot drift from `_scene_information`
#: -- the rule `codecs.bgd` and `psw.CORONA_SCHEMA` state.
SCENE_SCHEMA = {
    "ambient": (SCENE_AMBIENT, "f", 4),
    "directional": (SCENE_DIRECTIONAL, "f", 4),
    "specular": (SCENE_SPECULAR, "f", 4),
    "fog_colour": (SCENE_FOG_COLOUR, "B", 4),
    "sky_darkener": (SCENE_SKY_DARKENER, "B", 4),
    "fog_start": (SCENE_FOG_START, "f", 1),
    "fog_end": (SCENE_FOG_END, "f", 1),
    "sun_corona_colour": (SCENE_SUN_CORONA_COLOUR, "f", 4),
    "draw_sun": (SCENE_DRAW_SUN, "i", 1),
    "draw_coronas": (SCENE_DRAW_CORONAS, "i", 1),
}

#: The header's own light block, outside the three scene records.
LIGHT_SCHEMA = {
    "light_direction": (pss.OFF_LIGHT_DIRECTION, "f", 4),
    "sun_properties": (pss.OFF_SUN_PROPERTIES, "I", 1),
    "sun_radius": (pss.OFF_SUN_RADIUS, "f", 1),
}


class EnvironmentNotWritable(ValueError):
    """A refused environment write, carrying which field and why."""

    def __init__(self, message, kind="semantic", path="pss/environment"):
        ValueError.__init__(self, message)
        self.kind = kind
        self.path = path


def _pack_field(out, at, code, arity, value, name, endian):
    values = tuple(value) if isinstance(value, (tuple, list)) else (value,)
    if len(values) != arity:
        raise EnvironmentNotWritable(
            "%s takes %d value(s), got %d" % (name, arity, len(values)),
            path="pss/environment/%s" % name)
    if code == "B":
        for v in values:
            if not (0 <= int(v) <= 255):
                raise EnvironmentNotWritable(
                    "%s is an RwRGBA byte quad; %r is not 0..255"
                    % (name, v), path="pss/environment/%s" % name)
        values = tuple(int(v) & 0xFF for v in values)
    elif code == "f":
        for v in values:
            if v != v or abs(float(v)) == float("inf"):
                raise EnvironmentNotWritable(
                    "%s must be finite, got %r" % (name, v),
                    path="pss/environment/%s" % name)
        values = tuple(float(v) for v in values)
    else:
        values = tuple(int(v) for v in values)
    struct.pack_into(endian + "%d%s" % (arity, code), out, at, *values)


def apply_environment(blob, world, state=None, **fields):
    """Write named environment fields into a `.pss`. Returns bytes.

    `state` selects which `PSSSceneInformation` is written — 0 for weather
    off, 1 and 2 for the two rain states — or None to write the same values
    into all three. The light block fields (`light_direction`,
    `sun_properties`, `sun_radius`) are per-world and ignore `state`.

        out = apply_environment(blob, world, state=0,
                                fog_start=0.0, fog_end=1600.0,
                                fog_colour=(0x47, 0x4d, 0x53, 0xff),
                                ambient=(0.2, 0.2, 0.2, -1.0))

    **Every byte not named is carried.** Three of the record's fields have no
    settled reading and they are not written, which is why a caller can author
    an environment on a track whose remaining words nobody has explained.

    A field name this module does not know is a refusal rather than a silent
    no-op: a typo that writes nothing is the worst outcome available.
    """
    endian = world.endian
    out = bytearray(blob)
    if len(out) < pss.HEADER_SIZE:
        raise EnvironmentNotWritable(
            "this file is %d bytes and PSSStaticWorld is %d"
            % (len(out), pss.HEADER_SIZE), kind="serialisation")
    if state is not None and not (0 <= state < pss.WEATHER_STATES):
        raise EnvironmentNotWritable(
            "weather state %r is outside ePSS_WEATHER_OFF..ON_MAX (0..%d)"
            % (state, pss.WEATHER_STATES - 1))
    unknown = [k for k in fields
               if k not in SCENE_SCHEMA and k not in LIGHT_SCHEMA]
    if unknown:
        raise EnvironmentNotWritable(
            "no environment field named %s; this module writes %s"
            % (", ".join(sorted(unknown)),
               ", ".join(sorted(list(SCENE_SCHEMA) + list(LIGHT_SCHEMA)))))
    states = range(pss.WEATHER_STATES) if state is None else (state,)
    for name, value in sorted(fields.items()):
        if name in LIGHT_SCHEMA:
            at, code, arity = LIGHT_SCHEMA[name]
            _pack_field(out, at, code, arity, value, name, endian)
            continue
        rel, code, arity = SCENE_SCHEMA[name]
        for s in states:
            base = pss.OFF_WEATHER + s * pss.SCENE_INFO_SIZE
            _pack_field(out, base + rel, code, arity, value, name, endian)
    return bytes(out)
