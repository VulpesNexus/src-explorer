"""
srcsdk.bin.rwchunk — the RenderWare binary-stream chunk tree (L1 primitive).

A RenderWare stream is a recursive tree of chunks, each a 12-byte header
followed by a payload of exactly `size` bytes:

    +0  u32 type      plugin id: (vendor << 8) | id
    +4  u32 size      payload length, header excluded
    +8  u32 version   packed library id (version + build)

[OBS] Verified on the project's own corpus: all 426 `.rws` and `.dff` files
across the PS2, Xbox and GameCube retail dumps decompose into a chunk tree that
tiles each file *exactly* — zero leftover bytes, zero overruns. That is a
decisive structural witness, not an assumption imported from documentation.

Two kinds of node, and the distinction is deliberately evidence-graded:

  * **Known containers** — the ids RenderWare itself defines as holding child
    chunks (CLUMP, GEOMETRY, EXTENSION, ...).

    **The ids and their names are first-party as of 2026-07-29.** They come from
    RenderWare's own headers: `MAKECHUNKID` and `enum RwPluginVendor` and `enum
    RwCorePluginID` in `batype.h`, the 111-entry Criterion toolkit registry in
    `rpcriter.h`, and `enum RwCriterionWorldID` in `rpworld.h`. The librw
    reference vendored under `Reversing/Documentation/Community Tools` agrees and
    remains as independent corroboration; where it differs it is noted, because
    a clean-room reimplementation reconstructing an enum can reconstruct it
    slightly wrong. Graded [OBS] for the values and the names.

    "This id nests" is a **separate claim and still [SUP]**: no header states it
    in one table. It is read off the drivers' stream readers and confirmed by the
    corpus tiling exactly. Naming an id does not tell you its shape.
  * **Inferred containers** — unknown / vendor-specific ids (Burnout 2 uses
    vendor 8, e.g. 0x0809) whose payload nonetheless tiles exactly into child
    chunks that all carry the parent's library id. Graded [INF] and *flagged on
    the node*, so no caller mistakes a heuristic for a spec.

Anything else is a leaf and its payload is carried verbatim. That is what makes
authoring safe long before every chunk's semantics are known: the tree can be
edited structurally — swap a texture, retarget a version, replace one atomic --
while every byte the SDK does not understand survives untouched.

Stdlib-only. Endianness comes from the Context (GameCube streams are big-endian).
"""
import collections
import struct

from .binio import BinaryReader, BinaryWriter, LE, BinaryError
from ..core import provenance

HEADER_SIZE = 12

# ---------------------------------------------------------------- ids --------
# A chunk id is `(vendor << 8) | id`, and this is now first-party rather than
# reconstructed — `batype.h` defines the macro and both halves:
#
#     #define MAKECHUNKID(vendorID, chunkID) \
#         (((vendorID & 0xFFFFFF) << 8) | (chunkID & 0xFF))
#     #define GETOBJECTID(chunkID) (chunkID & 0xFF)
#     #define GETVENDORID(chunkID) ((chunkID >> 8) & 0xFFFFFF)
#
# `RwPluginVendor`, complete and quoted. The header explains what a vendor id is
# *for*: "A customer must reserve a vendor ID in order to be able to write
# toolkits (this prevents clashes between toolkits)."
VEND_CORE = 0                   # rwVENDORID_CORE
VEND_CRITERIONTK = 1            # rwVENDORID_CRITERIONTK
VEND_REDLINERACER = 2           # rwVENDORID_REDLINERACER
VEND_CSLRD = 3                  # rwVENDORID_CSLRD
VEND_CRITERIONINT = 4           # rwVENDORID_CRITERIONINT
VEND_CRITERIONWORLD = 5         # rwVENDORID_CRITERIONWORLD
VEND_BETA = 6                   # rwVENDORID_BETA
VEND_CRITERIONRM = 7            # rwVENDORID_CRITERIONRM
VEND_AUDIO = 8                  # rwVENDORID_CRITERIONRWA — RenderWare Audio
VEND_PHYSICS = 9                # rwVENDORID_CRITERIONRWP — RenderWare Physics

#: The highest vendor first-party RenderWare ever allocated. `batype.h`'s
#: `RwPluginVendor` ends at `rwVENDORID_CRITERIONRWP` = 9, so a chunk id whose
#: vendor field exceeds this is not a RenderWare chunk id — which is what makes
#: it a usable gate on a container heuristic rather than another threshold.
VENDOR_MAX = VEND_PHYSICS


def GETVENDORID(chunk_id):                              # noqa: N802
    """`(chunkID >> 8) & 0xFFFFFF` — Criterion's own macro, spelled theirs."""
    return (chunk_id >> 8) & 0xFFFFFF


def GETOBJECTID(chunk_id):                              # noqa: N802
    """`chunkID & 0xFF`."""
    return chunk_id & 0xFF

# `VEND_RASTER = 10` and `VEND_DRIVER = 11` used to live here, taken from librw's
# `enum VendorID`. **They are not stream vendors and have been removed.** The
# official `RwPluginVendor` enum ends at 9, and librw's own comments say what its
# extra two are for — "Used for rasters (platform-specific)" and "driver/device
# allocation tags" — i.e. they are librw's internal memory-allocation tags, not
# ids that ever appear in a chunk header. Nothing in this corpus carries vendor
# 10 or 11, so nothing changes on disc; what changes is that the SDK no longer
# advertises two vendors RenderWare never defined.
#
# Note also which vendor 8 is: `rwVENDORID_CRITERIONRWA`, commented "RenderWare
# Audio" in Criterion's own header. That was recovered here from the Aug 5 debug
# build and is now confirmed by the vendor's source — two independent witnesses
# for the same number.

ID_STRUCT = 0x0001
ID_STRING = 0x0002
ID_EXTENSION = 0x0003
ID_CAMERA = 0x0005
ID_TEXTURE = 0x0006
ID_MATERIAL = 0x0007
ID_MATLIST = 0x0008
ID_WORLD = 0x000B
ID_MATRIX = 0x000D
ID_FRAMELIST = 0x000E
ID_GEOMETRY = 0x000F
ID_CLUMP = 0x0010
ID_LIGHT = 0x0012
ID_ATOMIC = 0x0014
ID_TEXTURENATIVE = 0x0015
ID_TEXDICTIONARY = 0x0016
ID_IMAGE = 0x0018
ID_GEOMETRYLIST = 0x001A
ID_HANIMANIMATION = 0x001B      # rwID_HANIMANIMATION — not "ANIMANIMATION"
ID_ANIMANIMATION = ID_HANIMANIMATION    # kept: the old name, cited elsewhere
ID_TOC = 0x0024                 # rwID_TOC — the RtTOC this project documents
ID_COLLTREE = 0x002C            # rwID_COLLTREE
ID_RIGHTTORENDER = 0x001F
ID_UVANIMDICT = 0x002B

# RenderWare Audio (vendor 8). [OBS] — named from the Aug 5 EE debug build:
# FinishLoadBank does RwStreamFindChunk(stream, 0x0809) and hands the result to
# _rwaWaveDictStreamRead, which itself tests for 0x080A and 0x080C.
ID_RWA_WAVE = 0x0802          # one wave: a record chunk plus a sample chunk
ID_RWA_WAVERECORD = 0x0803    # the serialized wave descriptor
ID_RWA_SAMPLEDATA = 0x0804    # the bulk sample payload, in the wave's own codec
ID_RWA_WAVEBANK = 0x0809      # the .rws root; located by FinishLoadBank
ID_RWA_WAVEDICT = 0x080A      # decodes to a RwaWaveDict (DWARF: 36 bytes)
# 0x080C is a *contents* chunk, not a payload: a u32 wave count followed by that
# many 0x0802 chunks. It is deliberately NOT in CONTAINER_IDS — the leading
# count means its payload does not tile as a pure chunk sequence, so the generic
# heuristic must not try. srcsdk.codecs.rwaudio decodes it.
ID_RWA_CONTENTS = 0x080C
# 0x080D and 0x080E, named 2026-07-29 from a directory correlation rather than
# from a symbol — so they are named for their *role*, which is what the evidence
# supports.
#
# **These are not a later generation of 0x0809.** That reading was recorded in
# this project and is refuted: Burnout 2 uses *both* ids — 386 files at 0x0809
# and 238 at 0x080D — and so does Burnout 3. What separates them is content:
#
#   0x0809 → child 0x080A   in forward/, reverse/, audio/, modes/, weather/,
#                            classic/   i.e. sound effects and game audio
#   0x080D → child 0x080E   in music/, music0/, music1/ on 236 of 238 files
#
# One title, two container types, one for banked effects and one for music.
ID_RWA_MUSICBANK = 0x080D     # the .rws root of a music stream
ID_RWA_MUSICDICT = 0x080E     # its sole child, as 0x080A is to 0x0809

ID_NAMES = {
    0x0000: "NAOBJECT", ID_STRUCT: "STRUCT", ID_STRING: "STRING",
    ID_EXTENSION: "EXTENSION", ID_CAMERA: "CAMERA", ID_TEXTURE: "TEXTURE",
    ID_MATERIAL: "MATERIAL", ID_MATLIST: "MATLIST", ID_WORLD: "WORLD",
    ID_MATRIX: "MATRIX", ID_FRAMELIST: "FRAMELIST", ID_GEOMETRY: "GEOMETRY",
    ID_CLUMP: "CLUMP", ID_LIGHT: "LIGHT", ID_ATOMIC: "ATOMIC",
    ID_TEXTURENATIVE: "TEXTURENATIVE", ID_TEXDICTIONARY: "TEXDICTIONARY",
    ID_IMAGE: "IMAGE", ID_GEOMETRYLIST: "GEOMETRYLIST",
    ID_HANIMANIMATION: "HANIMANIMATION", ID_RIGHTTORENDER: "RIGHTTORENDER",
    ID_UVANIMDICT: "UVANIMDICT", ID_TOC: "TOC", ID_COLLTREE: "COLLTREE",
    # ---- Criterion toolkit plugins, vendor 1 (leaves inside EXTENSION) ----
    # Every name below is now `rpcriter.h`'s own, not an abbreviation invented
    # here. The registry allocates ids in two blocks — Rp plugins 0x01..0x38 and
    # Rt toolkits 0x80..0xC2 — which matters for the two Burnout ids further
    # down.
    0x0108: "ANIM",             # rwID_ANIMPLUGIN; see ID_NOTES — never read
    0x0110: "SKYMIPMAPVAL",     # rwID_SKYMIPMAPVAL
    0x0116: "SKIN",             # rwID_SKINPLUGIN
    0x011E: "HANIM",            # rwID_HANIMPLUGIN
    0x011F: "USERDATA",         # rwID_USERDATAPLUGIN
    0x0120: "MATERIALEFFECTS",  # rwID_MATERIALEFFECTSPLUGIN (a.k.a. matfx)
    0x0127: "ANISOT",           # rwID_ANISOTPLUGIN
    0x0129: "GCNMAT",           # rwID_GCNMATPLUGIN — GameCube only
    0x012B: "XBOXMAT",          # rwID_XBOXMATPLUGIN — Xbox only
    0x0131: "PDS",              # rwID_PDSPLUGIN — Pipeline Delivery System
    0x0134: "ADC",              # rwID_ADCPLUGIN — the *official* ADC id
    0x0135: "UVANIM",           # rwID_UVANIMPLUGIN
    # ---- Burnout's two private ids, and where they come from ----
    # Both are vendor 1 with an id in **0x39..0x7F, the one large unallocated
    # band in Criterion's own registry** (71 ids wide, between the Rp block that
    # ends at 0x38 and the Rt block that starts at 0x80). That is not a
    # coincidence and it is not a clash: a team inside Criterion allocating
    # private plugin ids out of their own reserved gap is the safe thing to do,
    # and it is why neither number collides with anything official.
    #
    # 0x0163 is Burnout 2's ADC plugin, read out of the game rather than out of a
    # reference: RpADCPluginAttach@0x20D680 registers it on the engine and on
    # RpGeometry. The official id is 0x0134 above — a *different plugin*, and
    # attributing 0x0134 to librw (as this table did until 2026-07-29) understated
    # the evidence, since RenderWare's own header names it. Neither id occurs in
    # the Burnout 2 corpus.
    0x0163: "ADC(Burnout)",
    # ---- World plugins, vendor 5 (rpworld.h, enum RwCriterionWorldID) ----
    0x0501: "MATERIALMODULE",   # rwID_MATERIALMODULE
    0x0502: "MESHMODULE",       # rwID_MESHMODULE — the *runtime* RpMesh plugin
    0x050D: "WORLDPIPE",        # rwID_WORLDPIPEMODULE
    # 0x050E was labeled "MESH" here, which read as rwID_MESHMODULE (0x0502).
    # It is `rwID_BINMESHPLUGIN`, "Binary RpMesh pluginID" — the serialized mesh
    # list, a different thing from the plugin that owns meshes at runtime.
    0x050E: "BINMESH",          # rwID_BINMESHPLUGIN
    0x050F: "RXWORLDDEVICE",    # rwID_RXWORLDDEVICEMODULE
    0x0510: "NATIVEDATA",       # rwID_NATIVEDATAPLUGIN
    # Documented in rpworld.h as Xbox and GameCube only — the doxygen guard
    # reads `\if xbox ... \endif` / `\if gcn ... \endif`. See ID_PLATFORMS.
    0x0511: "VERTEXFMT",        # rwID_VERTEXFMTPLUGIN
    # RenderWare Audio (vendor 8) — named from the Aug 5 EE debug build
    ID_RWA_WAVE: "RWA_WAVE", ID_RWA_WAVERECORD: "RWA_WAVERECORD",
    ID_RWA_SAMPLEDATA: "RWA_SAMPLEDATA",
    ID_RWA_WAVEBANK: "RWA_WAVEBANK", ID_RWA_WAVEDICT: "RWA_WAVEDICT",
    ID_RWA_CONTENTS: "RWA_CONTENTS",
    ID_RWA_MUSICBANK: "RWA_MUSICBANK", ID_RWA_MUSICDICT: "RWA_MUSICDICT",
}

# ------------------------------------------------------- plugin registry -----
# **Every plugin stream reader Burnout 2 installs, and there are only four.**
#
# A RenderWare object can only interpret extension data for a plugin id that
# something registered a stream-read callback for; everything else is handed to
# _rwPluginRegistrySkipDataChunks and discarded. So this table is the complete
# answer to "which EXTENSION contents does the game actually read?" — and its
# complement is the complete answer to "which are inert?".
#
# Recovered by disassembling every caller of the five *RegisterPluginStream
# functions in the Aug 5 EE. The id is the *first* argument there
# (RwXxxRegisterPluginStream(pluginID, read, write, getSize)), unlike
# RwXxxRegisterPlugin(size, pluginID, ctor, dtor, copy) where it is the second
# -- reading the wrong one yields structure sizes that look like plausible ids.
READ_PLUGIN_IDS = {
    0x0110: ("RwTexture", "SkyRegister"),
    0x050E: ("RpGeometry, RpWorldSector", "_rpWorldObjRegisterExtensions"),
    0x0510: ("RpGeometry, RpWorldSector", "_rpWorldObjRegisterExtensions"),
    0x001F: ("RpAtomic, RpWorld, RpWorldSector",
             "_rpWorldObjRegisterExtensions"),
}


def reads_plugin(type_id):
    """Does Burnout 2 install a stream reader for this plugin id?

    False does not mean the chunk is malformed or unimportant — it means the
    engine skips it, so its bytes have no runtime effect and carrying them
    verbatim is exactly right.
    """
    return type_id in READ_PLUGIN_IDS


# What the SDK knows about a chunk id beyond its number, where that knowledge is
# about *Burnout 2's behavior* rather than about RenderWare's naming. Kept
# separate from ID_NAMES on purpose: ID_NAMES says "RenderWare calls this X",
# and inventing an entry there for an id nobody has named would turn a recovered
# fact into a fabricated name. See CLAIMS["rw.unregistered"].
ID_NOTES = {
    0x0108: "rwID_ANIMPLUGIN frame data; Burnout 2 has no RwFrame plugin API "
            "linked, so this is skipped at load",
    0x0165: "material plugin data; Burnout 2 has no RpMaterial plugin API "
            "linked, so this is skipped at load. Vendor 1, id 0x65 -- in the "
            "same unallocated 0x39..0x7F band as Burnout's ADC id 0x0163, and "
            "like it, named by nobody",
}


def id_note(type_id):
    """A recovered remark about this id in Burnout 2, or '' if there is none."""
    return ID_NOTES.get(type_id, "")


# Chunk ids RenderWare's own documentation restricts to particular platforms.
# Kept as data rather than prose because Explorer should be able to say "this
# chunk cannot appear in a PS2 file" without a reader having to know it.
#
# Only ids with a *documented* restriction go here. An id that merely happens not
# to occur on a platform in this corpus is absent, since absence in three dumps
# is not a specification.
ID_PLATFORMS = {
    0x0129: ("gamecube",),      # rwID_GCNMATPLUGIN — "GameCube specific"
    0x012B: ("xbox",),          # rwID_XBOXMATPLUGIN — "Xbox specific"
    0x0511: ("xbox", "gamecube"),   # rwID_VERTEXFMTPLUGIN — \if xbox / \if gcn
}


def id_platforms(type_id):
    """Platforms this chunk id is documented as being restricted to, or ()."""
    return ID_PLATFORMS.get(type_id, ())


VENDOR_NAMES = {
    VEND_CORE: "core", VEND_CRITERIONTK: "toolkit",
    VEND_REDLINERACER: "redlineracer", VEND_CSLRD: "cslrd",
    VEND_CRITERIONINT: "internal", VEND_CRITERIONWORLD: "world",
    VEND_BETA: "beta", VEND_CRITERIONRM: "rm",
    VEND_AUDIO: "rwaudio", VEND_PHYSICS: "rwphysics",
}

# Ids RenderWare defines as nesting child chunks.
CONTAINER_IDS = frozenset([
    ID_EXTENSION, ID_CAMERA, ID_TEXTURE, ID_MATERIAL, ID_MATLIST, ID_WORLD,
    ID_FRAMELIST, ID_GEOMETRY, ID_CLUMP, ID_LIGHT, ID_ATOMIC,
    ID_TEXTURENATIVE, ID_TEXDICTIONARY, ID_GEOMETRYLIST, ID_ANIMANIMATION,
    ID_UVANIMDICT,
    # RenderWare Audio: FinishLoadBank finds 0x0809 and hands the *stream* to
    # _rwaWaveDictStreamRead, which then reads 0x080A/0x080C from inside it --
    # so 0x0809 nests, on the game's own authority rather than by heuristic.
    ID_RWA_WAVEBANK,
    # 0x080D nests for the same reason 0x0809 does: its payload opens with a
    # single 0x080E child carrying the parent's library id, on 238 of 238 files.
    ID_RWA_MUSICBANK,
])

# Ids that are always raw payload; never probe these for children.
LEAF_IDS = frozenset([ID_STRUCT, ID_STRING, ID_RIGHTTORENDER, ID_MATRIX,
                      ID_IMAGE])


def vendor_of(type_id):
    return (type_id >> 8) & 0xFFFFFF


def id_name(type_id):
    n = ID_NAMES.get(type_id)
    if n:
        return n
    v = vendor_of(type_id)
    return "%s:0x%02X" % (VENDOR_NAMES.get(v, "vend%d" % v), type_id & 0xFF)


# ------------------------------------------------------------ version --------
# Mirrors librw's libraryIDPack / libraryIDUnpackVersion (src/rwbase.h).
# Two encodings exist: pre-3.2 streams store version>>8 in the low 16 bits;
# 3.2+ streams pack version and build together. Burnout 2 uses both — .dff are
# 0x00000310 (old form, RW 3.1) and .rws are 0x0800FFFF / 0x1003FFFF (new form).
def unpack_version(libid):
    """Packed library id → (version, build). Version is e.g. 0x34003 for 3.4."""
    if libid & 0xFFFF0000:
        return (((libid >> 14) & 0x3FF00) + 0x30000) | ((libid >> 16) & 0x3F), \
            libid & 0xFFFF
    return libid << 8, 0


def pack_version(version, build=0):
    """(version, build) → packed library id. Exact inverse of unpack_version."""
    if version <= 0x31000:
        return version >> 8
    return (((version - 0x30000) & 0x3FF00) << 14
            | (version & 0x3F) << 16
            | (build & 0xFFFF))


def version_string(libid):
    """'3.4.0.3 build 0xFFFF' — human form of a packed library id.

    The unpacked version is laid out as 0xMmpr..r: major at bits 16–19, minor at
    12–15, patch at 8–11, and the revision in the low 6 bits (which is where
    libraryIDPack puts `version & 0x3F`). So RW 3.4.0.3 is 0x00034003.
    """
    v, b = unpack_version(libid)
    return "%d.%d.%d.%d%s" % ((v >> 16) & 0xF, (v >> 12) & 0xF,
                              (v >> 8) & 0xF, v & 0x3F,
                              " build 0x%04X" % b if b else "")


def plausible_version(libid):
    """Cheap gate used by the container heuristic. RenderWare 3.x only."""
    if libid == 0:
        return False
    v, _ = unpack_version(libid)
    major = (v >> 16) & 0x3F
    return major == 3


# --------------------------------------------------------------- node --------
class RwChunk(object):
    """One node of a RenderWare stream.

    Exactly one of `payload` (leaf) and `children` (container) is meaningful.
    `inferred_container` records that the nesting came from the tiling heuristic
    rather than from a documented id — validate() surfaces it, callers can
    refuse to rely on it.
    """

    __slots__ = ("type_id", "version", "payload", "children",
                 "inferred_container", "offset", "understated", "missing")

    def __init__(self, type_id, version, payload=None, children=None,
                 inferred_container=False, offset=0, understated=0,
                 missing=0):
        self.type_id = type_id
        self.version = version
        self.payload = payload
        self.children = children
        self.inferred_container = inferred_container
        self.offset = offset            # absolute offset in the source blob
        #: How many bytes this chunk's ORIGINAL header under-declared.
        #:
        #: Non-zero only where the source file's size field was smaller than
        #: the children actually occupy (see `_understated_container`). The
        #: model holds the true extent — `size` is recomputed from the
        #: children and is what any consumer should use — while `write` puts
        #: the original, wrong number back, because reproducing the file means
        #: reproducing its defects too. Without this, learning to read those 67
        #: files would have silently broken their round-trip.
        self.understated = understated
        #: Bytes the header counts and the file does not have (`parse_cut`).
        #: They are in `size`, so a cut file is written back as it was.
        self.missing = missing

    # ---- shape ----
    @property
    def is_container(self):
        return self.children is not None

    @property
    def size(self):
        """Payload size in bytes, header excluded — recomputed, never cached."""
        if self.children is None:
            return len(self.payload or b"") + self.missing
        return sum(HEADER_SIZE + c.size for c in self.children) + self.missing

    @property
    def total_size(self):
        return HEADER_SIZE + self.size

    @property
    def name(self):
        return id_name(self.type_id)

    # ---- navigation ----
    def walk(self, depth=0):
        """Depth-first (self, depth) over the whole subtree."""
        yield self, depth
        for c in (self.children or ()):
            for item in c.walk(depth + 1):
                yield item

    def find(self, type_id):
        """First descendant with this id (self included), or None."""
        for node, _ in self.walk():
            if node.type_id == type_id:
                return node
        return None

    def find_all(self, type_id):
        return [n for n, _ in self.walk() if n.type_id == type_id]

    def child(self, type_id):
        for c in (self.children or ()):
            if c.type_id == type_id:
                return c
        return None

    def leaf_bytes(self):
        """Payload of a leaf; raises for a container (which has no own bytes)."""
        if self.children is not None:
            raise ValueError("%s is a container, not a leaf" % self.name)
        return self.payload or b""

    # ---- serialize ----
    def write(self, w):
        w.u32(self.type_id)
        w.u32(self.size - self.understated)
        w.u32(self.version)
        if self.children is None:
            w.raw(self.payload or b"")
        else:
            for c in self.children:
                c.write(w)
        return w

    def to_bytes(self, endian=LE):
        return self.write(BinaryWriter(endian)).getvalue()

    # ---- equality (structural; used by the round-trip harness) ----
    def _asdict(self):
        return collections.OrderedDict([
            ("type_id", self.type_id),
            ("version", self.version),
            ("payload", self.payload),
            ("children", list(self.children) if self.children is not None
             else None),
        ])

    def __eq__(self, other):
        return (isinstance(other, RwChunk)
                and self.type_id == other.type_id
                and self.version == other.version
                and self.payload == other.payload
                and self.children == other.children)

    def __ne__(self, other):
        return not self.__eq__(other)

    def __repr__(self):
        kind = ("%d children" % len(self.children) if self.is_container
                else "%d B" % len(self.payload or b""))
        return "RwChunk(%s, %s, %s)" % (self.name, kind,
                                        version_string(self.version))

    def tree(self, max_depth=99, max_nodes=400):
        """Indented rendering of the subtree — the CLI's whole output."""
        lines = []
        for node, depth in self.walk():
            if depth > max_depth:
                continue
            if len(lines) >= max_nodes:
                lines.append("  ... truncated")
                break
            mark = "~" if node.inferred_container else " "
            body = ("%d children" % len(node.children) if node.is_container
                    else "%d B" % len(node.payload or b""))
            lines.append("%s%s0x%04X %-14s %-12s %s"
                         % ("  " * depth, mark, node.type_id, node.name, body,
                            version_string(node.version)))
        return "\n".join(lines)


# -------------------------------------------------------------- parse --------
def _tile(r, parent_version, depth, max_depth):
    """Try to split r's whole window into child chunks.

    Returns the child list, or None if the window does not tile exactly. The
    test is deliberately strict — exact coverage, plausible RenderWare 3.x
    library id, and every child carrying the parent's library id — because a
    loose test would silently reinterpret opaque plugin data as structure.
    """
    if r.size < HEADER_SIZE:
        return None
    kids = []
    while not r.eof():
        if r.remaining() < HEADER_SIZE:
            return None
        head = r.peek(HEADER_SIZE)
        t, sz, ver = struct.unpack(r.endian + "III", head)
        if t == 0 or sz > r.remaining() - HEADER_SIZE:
            return None
        if ver != parent_version or not plausible_version(ver):
            return None
        kids.append(_read_chunk(r, depth, max_depth))
    return kids or None


def _read_chunk(r, depth, max_depth):
    off = r.abs_tell()
    type_id = r.u32()
    size = r.u32()
    version = r.u32()
    if size > r.remaining():
        raise BinaryError("chunk %s declares %d bytes, %d remain"
                          % (id_name(type_id), size, r.remaining()),
                          off, r.path)
    body = r.view(size, "%s/%s" % (r.path, id_name(type_id)))

    known = type_id in CONTAINER_IDS
    if known and size == 0:
        # An empty documented container is a container with no children, not a
        # zero-byte leaf. Both serialize identically; this keeps the model true.
        return RwChunk(type_id, version, None, [], offset=off)
    probe = (depth < max_depth and size >= HEADER_SIZE
             and type_id not in LEAF_IDS
             and (known or vendor_of(type_id) not in (VEND_CORE,
                                                      VEND_CRITERIONTK,
                                                      VEND_CRITERIONWORLD)))
    if probe:
        kids = _tile(body.child(body.path), version, depth + 1, max_depth)
        if kids is not None:
            return RwChunk(type_id, version, None, kids,
                           inferred_container=not known, offset=off)
        # A documented container that refuses to tile is a real anomaly; keep
        # the bytes and let validate() report it rather than losing data.
        body.seek(0)
    return RwChunk(type_id, version, body.bytes(size), None, offset=off)


def parse_stream(blob, endian=LE, max_depth=32, path="rw", tail=None):
    """Whole file → list of top-level RwChunk. Raises BinaryError if it does
    not tile exactly; that failure is itself the format check.

    `tail` opts into tolerating a **sub-header remainder** and is the only way
    to get it: pass a list and a trailing run shorter than `HEADER_SIZE` is
    appended to it as `(offset, bytes)` instead of raising.

    **This is not a loosened check.** A run of fewer than 12 bytes cannot be a
    chunk header *by construction*, so it is not a candidate chunk that is being
    excused — it is trailing data the container does not describe, and the
    caller is handed it to report. A remainder of 12 or more still raises,
    because that one could have been a chunk and failing to tile is the format
    check working.

    Measured: **67 of 764 Burnout 2 `.rws` files end this way** — 66 with four
    bytes and one with eight. The value is not a sentinel (56 of the 66 are
    zero, the rest look like an uncleared buffer: `fdf000ff`, `0e404313`,
    `e0e0eeee`), which is why it is carried and reported rather than parsed.
    Refusing the whole file for it cost every one of those files its audio.
    """
    r = BinaryReader(blob, endian=endian, path=path)
    out = []
    while not r.eof():
        if r.remaining() < HEADER_SIZE:
            if tail is None:
                raise BinaryError("%d trailing bytes are not a chunk header"
                                  % r.remaining(), r.abs_tell(), path)
            slack = r.remaining()
            fixed = _understated_container(blob, out, slack, endian, max_depth,
                                           path)
            if fixed is not None:
                out[-1] = fixed
                tail.append((r.abs_tell(), b"", slack))
                break
            tail.append((r.abs_tell(), r.bytes(slack), 0))
            break
        node = _read_chunk(r, 0, max_depth)
        # A **documented** container that came back as a leaf did not tile,
        # which `_read_chunk` itself calls a real anomaly. Ask whether its own
        # children explain the file better than its declared size does --
        # here, where the answer is certain, rather than after the walk has
        # already stepped into the middle of a header and lost its place.
        if node.children is None and node.type_id in CONTAINER_IDS:
            fixed = _resynchronise(blob, node, endian, max_depth, path)
            if fixed is not None:
                node, resumed = fixed
                r.seek(resumed)
            elif tail is not None:
                padded = _understated_then_padded(blob, node, endian,
                                                  max_depth, path)
                if padded is not None:
                    node, end = padded
                    out.append(node)
                    tail.append((end, bytes(blob[end:]), node.understated))
                    break
        out.append(node)
    return out


def parse_cut(blob, endian=LE, max_depth=32, path="rw"):
    """`(chunks, tail)` of a file that ends before its last chunk does.

    What is whole is read as ever. The cut goes through one chunk of each
    level; that one keeps what is there and counts the rest in `missing`. The
    start of a chunk header at the very end is not a chunk: it is the tail,
    as `parse_stream` gives it.
    """
    tail = []

    def read(at, end, version, depth):
        out = []
        while at < end and len(blob) - at >= HEADER_SIZE:
            kind, size, ver = struct.unpack_from(endian + "III", blob, at)
            body = at + HEADER_SIZE
            if (kind == 0 or not plausible_version(ver) or body + size > end
                    or version not in (None, ver)):
                return []
            if body + size <= len(blob):
                out.append(_read_chunk(
                    BinaryReader(blob, start=at, endian=endian, path=path),
                    depth, max_depth))
            else:
                kids = read(body, body + size, ver, depth + 1) \
                    if kind in CONTAINER_IDS and depth < max_depth else []
                held = sum(HEADER_SIZE + k.size for k in kids) if kids \
                    else len(blob) - body
                out.append(RwChunk(
                    kind, ver, None if kids else bytes(blob[body:]),
                    kids or None, offset=at, missing=size - held))
            at = body + size
        if at < min(end, len(blob)) and not tail:
            tail.append((at, bytes(blob[at:]), 0))
        return out
    return read(0, 1 << 62, None, 0), tail


def _understated_then_padded(blob, node, endian, max_depth, path):
    """`_understated_container`'s fault with zero padding after the bank.

    `AUDIO/WEATHER/DRY.RWS` of the Burnout 2 PS2 prototypes of July 27 and
    29, 2002: the wave bank states 76,536 bytes, its children tile to 76,540
    exactly like every other bank of those discs, and 64 zero bytes follow.
    With no padding the shortfall is a ragged end of file, which
    `parse_stream` sees; with it, the zeros read as empty chunks and the
    file's three waves were never listed. Accepted only when every byte past
    the longer reading is zero.
    """
    off = node.offset
    fmt = "<3I" if endian == LE else ">3I"
    _type, size, version = struct.unpack_from(fmt, blob, off)
    end = child_extent(blob, off + HEADER_SIZE, version, endian)
    slack = end - (off + HEADER_SIZE + size)
    if not 0 < slack < HEADER_SIZE or end >= len(blob) \
            or bytes(blob[end:]).strip(b"\0"):
        return None
    fixed = _understated_container(blob[:end], [node], slack, endian,
                                   max_depth, path)
    return (fixed, end) if fixed is not None else None


def _resynchronise(blob, last, endian, max_depth, path):
    """The previous chunk re-read as far as its children actually go.

    **A measured writer defect in Criterion's Burnout 1 exporter**, and the
    second one this module has had to absorb — see `_understated_container`,
    which is the same fault reached from the other side. There, the shortfall
    was smaller than a header and surfaced as a ragged end of file. Here the
    bytes the container failed to claim are themselves well-formed chunks, so
    the parse does not run short: it walks straight off the end of the last
    child into the middle of the next header and refuses a file that is not
    actually malformed.

    The law is exact on all **154 Burnout 1 `.dff`** across the Xbox retail
    build: a `CLUMP` declares `true_size - 12 * numAtomics`, i.e. the writer
    summed each atomic's payload and never added its 12-byte header. 88 files
    hold one atomic and lose 12 bytes, 37 hold five and lose 60, and the
    largest holds nine and loses 108.

    **RenderWare itself never notices, which is why the bug shipped.**
    `RpClumpStreamRead` takes `numAtomics` from the `STRUCT` and then reads
    that many `ATOMIC` chunks straight out of the stream; it does not bound
    them by the clump's declared size. So the size field is advisory for a
    container the reader walks by count, and the atomics are genuinely
    *inside* the clump — the arithmetic says so, at 12 bytes per missing
    header, on every file.

    Deliberately structural. This function knows nothing about clumps or
    atomics: it re-reads the previous chunk at the extent its **own children
    tile to** and accepts that reading only if the whole remainder of the file
    then tiles as well. Nothing here can rescue a chunk whose children do not
    fit, and it never runs on a file that parsed.
    """
    # Only a leaf. A chunk that already tiled is not missing anything — the
    # same precondition `_understated_container` states, for the same reason.
    if last.children is not None or not last.payload:
        return None
    off = last.offset
    if off is None or off + HEADER_SIZE > len(blob):
        return None
    fmt = "<I" if endian == LE else ">I"
    size = struct.unpack_from(fmt, blob, off + 4)[0]
    version = struct.unpack_from(fmt, blob, off + 8)[0]
    extent = child_extent(blob, off + HEADER_SIZE, version, endian)
    slack = extent - (off + HEADER_SIZE + size)
    if slack <= 0 or extent > len(blob):
        return None
    # **Shortfalls smaller than a header belong to `_understated_container`,
    # and must keep belonging to it.** That case surfaces as a ragged end of
    # file, is *deliberately* gated behind the caller passing a `tail`
    # collector, and `parse_stream` documents that opt-in as the only way to
    # get tolerance. Repairing it eagerly here would take the decision away
    # from the caller and give one fault two owners — two rwchunk tests
    # encode that contract and both failed the moment this function claimed
    # the case. The Generation 0 defect is always at least one whole header
    # (12 bytes per atomic, and the one-atomic files parse unaided), so the
    # boundary costs it nothing.
    if slack < HEADER_SIZE:
        return None
    patched = (blob[:off + 4] + struct.pack(fmt, size + slack)
               + blob[off + 8:])
    r = BinaryReader(patched, endian=endian, path=path)
    r.seek(off)
    try:
        fixed = _read_chunk(r, 0, max_depth)
    except BinaryError:
        return None
    if fixed.children is None or r.abs_tell() != extent:
        return None
    # The correction must explain the *rest of the file*, not merely this
    # chunk. Without this the function would happily swallow a leaf whose
    # payload starts with something header-shaped.
    probe = BinaryReader(blob, endian=endian, path=path)
    probe.seek(extent)
    while not probe.eof():
        if probe.remaining() < HEADER_SIZE:
            return None
        try:
            _read_chunk(probe, 0, max_depth)
        except BinaryError:
            return None
    # Remember the original, wrong number so `write` reproduces the file
    # exactly. Reading a defect must not mean re-emitting it corrected.
    fixed.understated = slack
    return fixed, extent


def child_extent(blob, start, version, endian=LE):
    """Where a run of same-version chunks beginning at `start` stops tiling.

    The same plausibility test `_tile` applies, without a declared end to
    stop at — which is the whole point, since the declared end is the number
    under suspicion.
    """
    fmt = "<III" if endian == LE else ">III"
    at = start
    while at + HEADER_SIZE <= len(blob):
        t, sz, ver = struct.unpack_from(fmt, blob, at)
        if t == 0 or ver != version or not plausible_version(ver):
            break
        if at + HEADER_SIZE + sz > len(blob):
            break
        at += HEADER_SIZE + sz
    return at


def _understated_container(blob, out, slack, endian, max_depth, path):
    """The last chunk re-read `slack` bytes longer, when that makes it tile.

    **A measured writer defect, not a guess.** 67 of 764 Burnout 2 `.rws` end
    with a run shorter than a chunk header, and in every one of them the
    picture is the same: the root `RWA_WAVEBANK` holds `RWA_WAVEDICT` (68
    bytes) followed by `RWA_CONTENTS`, and those children tile **exactly** to
    the parent's declared size **+4** — the same four bytes that are sitting
    unclaimed at the end of the file. 66 files overrun by +4 with a 4-byte
    remainder and one by +4 with 8; no other combination occurs.

    So two readings disagree about one number and the children's is the one
    three things corroborate: they tile exactly at the larger extent, the bytes
    are physically present, and the result decodes to a wave dictionary of
    named entries with valid UUIDs (`cpgreal2`, `cpgreal1`, `cpgfunda` in
    `COMPCSA.RWS`) where the declared size yields nothing at all.

    Deliberately narrow. It applies only when the last top-level chunk is a
    **leaf that failed to tile**, the shortfall is **less than a header**, and
    the longer read tiles **exactly** — so it cannot rescue a chunk whose
    children genuinely do not fit, and it never runs on a file that parsed.
    """
    if not out or slack <= 0 or slack >= HEADER_SIZE:
        return None
    last = out[-1]
    # Only a leaf: a chunk that already tiled is not missing anything.
    if last.children is not None or last.payload is None:
        return None
    off = last.offset
    if off is None or off + HEADER_SIZE > len(blob):
        return None
    fmt = "<I" if endian == LE else ">I"
    size = struct.unpack_from(fmt, blob, off + 4)[0]
    patched = (blob[:off + 4] + struct.pack(fmt, size + slack)
               + blob[off + 8:])
    r = BinaryReader(patched, endian=endian, path=path)
    r.seek(off)
    try:
        fixed = _read_chunk(r, 0, max_depth)
    except BinaryError:
        return None
    # It must now be a container, and it must have consumed the whole file.
    if fixed.children is None or not r.eof():
        return None
    # Remember the original, wrong number so `write` reproduces the file
    # exactly. Reading a defect must not mean re-emitting it corrected.
    fixed.understated = slack
    return fixed


def write_stream(chunks, endian=LE):
    w = BinaryWriter(endian)
    for c in chunks:
        c.write(w)
    return w.getvalue()


# ---------------------------------------------------------- provenance -------
CLAIMS = (
    provenance.Claim(
        "rw.header",
        "A RenderWare stream chunk is a 12-byte header {u32 type, u32 size, "
        "u32 libraryID} followed by exactly `size` payload bytes.",
        provenance.OBS,
        builds=("PS2 Retail", "Xbox Retail", "GC Retail"),
        witnesses=(provenance.OFFICIAL, provenance.BURNOUT, provenance.COMMUNITY),
        evidence="All 426 .rws/.dff files of the Burnout 2 assets tile "
                 "exactly under this rule: zero overruns, zero trailing bytes.",
        reproduce="python -m srcsdk.tools.rwdump --corpus"),
    provenance.Claim(
        "rw.ids",
        "Chunk type is (vendor << 8) | id; the core ids (STRUCT 0x01, CLUMP "
        "0x10, GEOMETRY 0x0F, EXTENSION 0x03, ...) are RenderWare's own. The "
        "packing is MAKECHUNKID(vendorID, chunkID); vendors run 0..9 and the "
        "Criterion toolkit allocates Rp plugins in 0x01..0x38 and Rt toolkits "
        "in 0x80..0xC2, leaving 0x39..0x7F unallocated.",
        provenance.OBS,
        builds=("PS2 Retail", "Xbox Retail", "GC Retail"),
        witnesses=(provenance.OFFICIAL, provenance.BURNOUT,
                   provenance.COMMUNITY),
        tier=provenance.DECLARED,
        evidence="**First-party since 2026-07-29.** `batype.h` defines "
                 "MAKECHUNKID/GETOBJECTID/GETVENDORID verbatim, `enum "
                 "RwPluginVendor` lists vendors 0..9, `enum RwCorePluginID` "
                 "names all 45 core ids, `rpcriter.h` names 111 toolkit ids and "
                 "`rpworld.h` names the vendor-5 world plugins. Every id this "
                 "module carries is present in one of those enums under the "
                 "name used here, except Burnout's own 0x0163/0x0165. Until "
                 "then the only naming witness was librw's clean-room enum "
                 "(still vendored, and it agrees), which is why this was [SUP]. "
                 "The corpus check is unchanged and independent: all 426 .rws "
                 "and .dff files tile exactly.",
        reproduce="python -m srcsdk.tools.rwdump <any .dff>"),
    provenance.Claim(
        "rw.version",
        "The library id packs version and build; pre-3.2 streams use the "
        "version>>8 short form, 3.2+ the packed form.",
        provenance.SUP,
        builds=("PS2 Retail", "Xbox Retail", "GC Retail"),
        witnesses=(provenance.BURNOUT, provenance.COMMUNITY),
        evidence="librw libraryIDPack/libraryIDUnpackVersion; observed ids "
                 "0x00000310 (.dff, RW 3.1), 0x0800FFFF (PS2 .rws, RW 3.2), "
                 "0x1003FFFF (Xbox/GC .rws, RW 3.4) round-trip through both.",
        reproduce="python -m unittest srcsdk.tests.test_rwchunk"),
    provenance.Claim(
        "rw.vendor8",
        "Vendor 8 is RenderWare Audio. A .rws is a RenderWare memory stream "
        "holding chunk 0x0809 (wave bank), whose children are 0x080A (a "
        "RwaWaveDict record) and 0x080C (a wave count followed by that many "
        "0x0802 waves, each a 0x0803 record and a 0x0804 sample chunk). The "
        "record layouts are in srcsdk.codecs.rwaudio's own claims.",
        provenance.OBS,
        builds=("PS2 Aug5 Prototype", "PS2 Retail", "Xbox Retail", "GC Retail"),
        witnesses=(provenance.OFFICIAL, provenance.BURNOUT),
        evidence="Aug 5 EE debug build: FinishLoadBank@0x1FDFF0 (returns "
                 "RwaWaveDict*) calls RwStreamOpen(rwSTREAMMEMORY, rwSTREAMREAD) "
                 "then loops RwStreamFindChunk(stream, 0x0809) -> "
                 "_rwaWaveDictStreamRead@0x273400, which itself tests the chunk "
                 "header type against 0x080A and 0x080C. 159 Rwa* functions and "
                 "83 Rwa* types (RwaWaveDict/RwaWaveDef/RwaWaveFormat) are named "
                 "in b2_dwarf.sqlite; retail RWA.IRX carries a 463-symbol "
                 ".symtab. Vendor 8 is absent from librw's VendorID enum -- this "
                 "is recovered from the game, not imported from documentation.",
        reproduce="python -m srcsdk.tools.rwdump --claims"),
    provenance.Claim(
        "rw.rwa.stream",
        "A second RenderWare Audio structure, 0x080D -> {0x080E header, 0x080F "
        "bulk}, occurs ONLY in the Xbox and GameCube music directories and "
        "never on PS2. Its role as streamed music is inferred from that "
        "distribution and its shape; no reader has been disassembled.",
        provenance.INF,
        builds=("Xbox Retail", "GC Retail"),
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        evidence="Root id census over the 418-file .rws corpus: 0x0809 appears "
                 "86 times on each of the three platforms (the shared bank "
                 "set); 0x080D appears 96x in Xbox music0/music1 and 64x in GC "
                 "music/, 0x on PS2. Scanning the Aug 5 EE for an immediate "
                 "load of 0x080D-0x0812 finds no function -- consistent with "
                 "PS2 never loading one (it streams music as .ivs instead). "
                 "Payload shape is a 2012-byte 0x080E beside a ~46 MB 0x080F.",
        reproduce="python -m srcsdk.tools.rwdump --corpus --ext .rws"),
    provenance.Claim(
        "rw.endian",
        "RenderWare binary streams are little-endian on every platform, "
        "including the big-endian GameCube target.",
        provenance.OBS,
        builds=("GC Retail",),
        witnesses=(provenance.OFFICIAL, provenance.BURNOUT, provenance.REVERSED),
        evidence="The GameCube dump's 150 .rws parse and tile exactly as "
                 "little-endian; read big-endian the very first chunk header is "
                 "nonsense (type 0x09080000, size 271060<<24).",
        reproduce="python -m srcsdk.tools.rwdump --corpus --platform gc"),
    provenance.Claim(
        "rw.unregistered",
        "Chunks 0x0108 (attached to frames) and 0x0165 (attached to "
        "materials) are RenderWare toolkit plugin data that Burnout 2 cannot "
        "read: the engine links no RwFrame or RpMaterial plugin registration "
        "API at all, so both are discarded by "
        "_rwPluginRegistrySkipDataChunks at load. Neither plugin is named by "
        "RenderWare documentation available to this project.",
        provenance.OBS,
        builds=("PS2 Aug5 Prototype", "PS2 Retail", "Xbox Retail"),
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        evidence="The Aug 5 EE .symtab holds 12,601 symbols and contains no "
                 "RwFrame*RegisterPlugin* and no RpMaterial*RegisterPlugin* "
                 "symbol; only five object types can register a stream plugin "
                 "(RpAtomic, RpGeometry, RpWorld, RpWorldSector, RwTexture), "
                 "and none of them is a frame or a material. "
                 "_rwPluginRegistrySkipDataChunks@0x14E7B0 is present, which "
                 "is the path RenderWare takes for extension data with no "
                 "registered reader. Corpus census: 0x0108 occurs 12 times, "
                 "always inside a FRAMELIST frame's EXTENSION, always with "
                 "the identical 8-byte payload ff ff ff ff 00 00 00 00; "
                 "0x0165 occurs 6 times, always inside a MATERIAL's "
                 "EXTENSION, always 8 zero bytes. Constant payloads with no "
                 "reader are exporter defaults. Neither id appears in librw's "
                 "PluginID enum nor in rwtools, DragonFF or Magic.TXD.",
        reproduce="python -m unittest srcsdk.tests.test_rwchunk"),
    provenance.Claim(
        "rw.registry",
        "Burnout 2 installs exactly four RenderWare plugin stream readers: "
        "0x0110 SKYMIPMAP on RwTexture, 0x050E MESH and 0x0510 NATIVEDATA on "
        "RpGeometry and RpWorldSector, and 0x001F RIGHTTORENDER on RpAtomic, "
        "RpWorld and RpWorldSector. Extension data under any other plugin id "
        "is skipped at load.",
        provenance.OBS,
        builds=("PS2 Aug5 Prototype",),
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        evidence="Every caller of the five *RegisterPluginStream functions in "
                 "the Aug 5 EE was disassembled; the eight call sites above "
                 "are all of them. The argument position matters and is easy "
                 "to get wrong: RwXxxRegisterPluginStream takes the plugin id "
                 "*first*, while RwXxxRegisterPlugin takes it *second* after "
                 "the structure size -- reading $a0 for the latter yields "
                 "sizes (0, 12, 92, 216) that look like plausible ids. "
                 "Confirmed against the same scan's RegisterPlugin results, "
                 "which show the matching extension slots being reserved. "
                 "Corollary: Burnout 2's ADC plugin is id 0x0163, not librw's "
                 "0x0134 -- RpADCPluginAttach@0x20D680 registers 0x0163 on the "
                 "engine and on RpGeometry, and registers no stream reader at "
                 "all, so ADC data is never read from a file.",
        reproduce="python -m unittest srcsdk.tests.test_rwchunk"),
    provenance.Claim(
        "rw.nesting.inferred",
        "For undocumented ids, nesting is accepted only when the payload tiles "
        "exactly into chunks that all carry the parent's library id. Such nodes "
        "are flagged inferred_container and their bytes round-trip regardless.",
        provenance.INF,
        builds=("PS2 Retail", "Xbox Retail", "GC Retail"),
        witnesses=(provenance.INFERENCE,),
        evidence="Heuristic defined in srcsdk.bin.rwchunk._tile; every accepted "
                 "split re-serializes byte-identically, so a wrong split costs "
                 "interpretation, never data.",
        reproduce="python -m unittest srcsdk.tests.test_rwstream"),
)


# ------------------------------------------------------- RenderWare 2 --------
# **A `.dff` is not necessarily RenderWare 3.** Deep Fighter (Criterion,
# Sep 1999) ships three `.dff` and one `.lis` in the *older* container, while
# its RenderWare 3.00 exports carry new extensions — `.dfx` for a clump,
# `.rw3` for a world. The extension is evidence about the year, not the format,
# and it points the wrong way from the obvious guess.
#
# The two grammars are told apart by their headers alone:
#
#     RW3   u32 type_id | u32 size | u32 library_id      (12 bytes)
#     RW2   4CC tag     | u32 size                       (8 bytes, no version)
#
# so `sniff()` already refuses an RW2 file — correctly, and silently. This
# exists so the refusal can *name* what it refused, which is the difference
# between "no codec claims this format" and "this is RenderWare 2, which the
# SDK does not read."

#: Container tags seen in the RW2 files held. Stored little-endian, so they
#: read reversed in a hex dump (`pmlc` is `clmp`). Not exhaustive and not
#: treated as such — membership is used to *raise* confidence, never to reject.
RW2_TAGS = frozenset((
    b"clmp",    # clump          b"strt",  struct
    b"strt", b"frml", b"geom", b"matl", b"mlst", b"txtr", b"surf",
    b"text", b"stng", b"atom", b"fram",
))

#: How many child chunks must tile the root exactly before the blob is called
#: RenderWare 2. Two headers landing on the parent's own byte count is not
#: something a wrong reading produces.
RW2_MIN_CHILDREN = 2


def _rw2_tiles(blob, start, end):
    """Count 8-byte-headed chunks tiling `[start, end)` exactly, else 0."""
    off, n = start, 0
    while off + 8 <= end:
        size = struct.unpack_from("<I", blob, off + 4)[0]
        nxt = off + 8 + size
        if size > end - start or nxt > end:
            return 0
        n += 1
        off = nxt
        if n > 256:
            return 0
    return n if off == end else 0


def renderware2_signature(blob):
    """`(tag, size, n_children)` for a RenderWare 2 stream, else `None`.

    **The acceptance test is exact tiling, not a plausible first header.** A
    RenderWare 2 file is usually one root container — `clmp` — so counting
    top-level chunks finds exactly one and proves nothing. What proves it is
    that the root's payload divides *exactly* into well-formed child chunks
    with nothing left over, which is the same standard `_tile` applies to
    inferred RW3 containers.

    **Measured, including what it misses.** It recognizes `Fish4.dff` and
    `rock.dff` (Deep Fighter) and returns `None` on `LEVER2.DFF`, `test.lis`
    and TrickStyle's `lonmap.dff`, whose root payload does not tile exactly at
    this depth — padding or a nested rule this project has not read, and
    deliberately has not gone looking for. So this answers **2 of the 4 known
    RW2 files**, and a `None` means *"not recognised"*, never *"not RW2"*.

    What it does not do is misfire: **0 of 53 Burnout RenderWare 3 files**
    (`.DIC`, `.RCX`, `.PSS`) are misread as RW2, because an RW3 `type_id` is a
    small integer whose bytes are not printable ASCII. A detector that is
    silent when unsure and never wrong when it speaks is usable; one that
    guesses is not.
    """
    if len(blob) < 16:
        return None
    tag = blob[0:4][::-1]
    if tag not in RW2_TAGS:
        return None
    size = struct.unpack_from("<I", blob, 4)[0]
    end = 8 + size
    if size < 8 or end > len(blob):
        return None
    n = _rw2_tiles(blob, 8, end)
    if n < RW2_MIN_CHILDREN:
        return None
    return (tag.decode("latin-1"), size, n)


def renderware_generation(blob):
    """`3`, `2` or `None` — which RenderWare container this is, by content.

    The one call a caller should make when an extension is not to be trusted.
    """
    if len(blob) >= 12:
        _t, _s, ver = struct.unpack_from("<III", blob, 0)
        if plausible_version(ver):
            return 3
    return 2 if renderware2_signature(blob) else None
