"""Generation 0 vehicles: a title header over relocated RenderWare objects.

PS2: named 136-byte RaceCarHeader (B1 DWARF), persistent PS2 mesh cache.
GameCube: 140-byte header prepends a texture-dictionary pointer; first owned
object is at176, not144. Native RW3.x geometry uses material list+32, mesh+96
and resource+100; rwgcinstance checks owner backlinks, compressed arrays and
GX lists. All162 held GC vehicles project; all378 PS2 paths retain their
geometry. The former claim that GC header semantics already passed was false.

PS2 body/LOD positions have a bounded writer. GC shares that semantic plan
(pcfwrite.GcPlan): body/LOD positions and any mesh's UVs are written in place
into the compact GX arrays; topology, normals and GX lists are carried, and an
unedited GC car still identity-reencodes every array and command.
GC local C8/CMPR skins reuse the shared GX decoder, read-only.
External texture owners, tags, damage and collision authoring remain separate boundaries. Extensions describe streamer slots; sizes are not fixed.
"""
import collections
import struct

from .base import Codec, Context, register
from ..bin import ps2dma
from ..bin.binio import BinaryError
from ..core import outline as outline_mod
from ..core import preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..model import mesh as mesh_mod
from ..model import ps2mesh, rwinstance, rwgcinstance
from ..validate.framework import Checker

#: A position must be a finite float, and a magnitude this large is not a
#: coordinate under any layout this format could have. It is the same figure
#: `codecs.gen2streamed` uses, and it is a property of the representation
#: rather than a threshold fitted to the corpus: the largest Generation 0
#: vehicle is a lorry.
COORD_LIMIT = 1e6

#: `RaceCarHeader`, Burnout 1's DWARF. 136 bytes.
HEADER_SIZE = 136
OFF_CLUMP = 0
OFF_CLUMP_LOD = 4
OFF_BODY_ATOMIC = 8
OFF_WHEEL_ATOMICS = 12
NUM_WHEEL_SLOTS = 10
OFF_BODY_LOD_ATOMIC = 52
OFF_SHINY_COLOURED = 56
OFF_SHINY = 60
OFF_GLASS = 64
OFF_TAGS = 68
OFF_CTAGS = 72
OFF_SUB_BBOX = 76
OFF_PHYSICS_BBOX = 80
OFF_MODEL_BBOX = 104
OFF_MODEL_TAGGED = 128
OFF_WHEEL_RADIUS = 132

#: Where the first object sits. **Measured on 216 of 216**, and used as a
#: candidate rather than a constant: `_solve_base` checks it.
FIRST_OBJECT = 144

#: `RpClump` 32, `RpAtomic` 112, `RpGeometry` 80 — Burnout 1's DWARF. Shared
#: with `codecs/pss.py`'s Generation 0 path; both read the same engine.
CLUMP_ATOMIC_LIST = 8
ATOMIC_IN_CLUMP_LINK = 64
ATOMIC_GEOMETRY = 24
GEOM_MATLIST = 16
MAX_ATOMICS = 64

#: `RpMaterial` 28, `PositionTag` 16, `CoronaTag` 32, `BoundingBoxTag` 52.
MATERIAL_SIZE = 28
MATERIAL_TEXTURE = 0

#: `RwTexture` is **96 bytes in Generation 0** (88 in Generation 1 — the
#: filter and addressing members are separate words here), with the 32-byte
#: name at +16. Same constant `codecs/pss.py` uses for the same reason.
TEXTURE_SIZE = 96
TEXTURE_NAME = 16
POSITION_TAG_SIZE = 16
CORONA_TAG_SIZE = 32
BBOX_TAG_SIZE = 52

#: The two streamed sizes. Not a check — recorded because `.ac*` being
#: `BURNOUT1_UNIT_SIZE` is the observation that ties the vehicle streamer to
#: the world streamer.
PLAY_CAR_SIZE = 512000
AI_CAR_SIZE = 307200

#: How many **distinct** objects a `RaceCarHeader`'s 20 pointer slots name.
#: Measured over every vehicle in the corpus: `{13: 30, 14: 402, 16: 30}`.
#: Used as a floor by `sniff()`; the ceiling is `len(slots)` itself, because a
#: real header reuses slots and can never reach the maximum. See `sniff()`.
MIN_DISTINCT_OBJECTS = 13

#: A plausibility bound on `wheelRadius`, in engine units. Not fitted to the
#: corpus — a bound, so a vehicle larger than any held would still open.
MAX_WHEEL_RADIUS = 10.0

CLAIMS = (
    provenance.Claim(
        "pcf.header", "PS2 RaceCarHeader is 136 bytes; GC prepends a dictionary pointer (140 bytes).",
        provenance.OBS, ("Burnout 1 PS2 DWARF", "B1 GC raw ownership census"),
        "378 PS2 and 162 GC files resolve their platform header owners. GC's first "
        "native dictionary is at 176 and shifts named fields by four bytes; the "
        "former shared 144-byte-base claim was superseded.",
        "python -m unittest srcsdk.tests.test_pcf srcsdk.tests.test_rwgcinstance"),
    provenance.Claim(
        "pcf.geometry", "Shared clump/atomic semantics with separate PS2 and compact GX native payloads.",
        provenance.OBS, ("RenderWare vendor declarations and GC pipeline consumers", "raw GX census"),
        "All 162 GC files contain 1008 native geometries and 2430 GX lists; "
        "positions, normals, UVs, materials and real frame transforms project. "
        "Independent PS2 pair controls corroborate quantization. 378 PS2 paths retain their geometry.",
        "python -m unittest srcsdk.tests.test_rwgcinstance srcsdk.tests.test_pcf"),
)

class Wheel(object):
    __slots__ = ("index", "atomic", "geometry")

    def __init__(self, index, atomic, geometry):
        self.index = index
        self.atomic = atomic
        self.geometry = geometry


class CarMesh(object):
    """One instanced mesh of one atomic.

    `role` is the **header's own name** for the atomic this mesh belongs to --
    `body`, `wheel0`..`wheel9` or `body_lod` — and `material` is the texture
    named by that mesh's own `RpMesh`, not by the atomic's whole material list.
    Both are read from the file; neither is inferred. See `_atomic_roles`.
    """

    __slots__ = ("group", "atomic_index", "mesh_index", "data", "span",
                 "block", "role", "material", "native", "state")

    def __init__(self, group, atomic_index, mesh_index, data, span,
                 role="", material=None, state=None):
        #: How its material is drawn, as `mesh.Scene` mesh extras.
        self.state = state or {}
        self.group = group
        self.atomic_index = atomic_index
        self.mesh_index = mesh_index
        self.data = data
        self.span = span
        self.block = None
        self.role = role
        self.material = material
        #: GameCube only: `(rwgcinstance.Geometry, Entry)` that owns this mesh.
        self.native = None

    def label(self):
        """The one name this mesh has, everywhere.

        **The role, because the file states it.** This used to be
        `clump.1.0` — the group, a sequential counter over atomics that
        *happened* to have geometry, and the mesh-cache index — which told a
        user nothing and did not even identify the atomic: the counter skips
        every atomic whose geometry pointer is null, so `1` is not the second
        atomic in the clump. `RaceCarHeader` names all of them, so the mesh
        is `body/mesh0`, and `MeshRecord.label()`'s rule — a mesh has one
        name and one owner — applies here too.
        """
        return "%s/mesh%d" % (self.role or self.group, self.mesh_index)


class RaceCar(object):
    """A parsed Generation 0 PS2 vehicle. Keeps the source bytes."""

    def __init__(self, blob, endian="<"):
        self.blob = blob
        self.endian = endian
        self.base = None
        self.base_reason = ""
        self.platform = "ps2"
        self.pointers = collections.OrderedDict()
        self.physics_bbox = ()
        self.model_bbox = ()
        self.model_tagged = 0
        self.wheel_radius = 0.0
        self.wheels = []
        self.meshes = []
        self.position_edits = {}
        self.native_geometries = []
        self.transforms = {}
        self.read_refusals = []
        self.atomics = 0
        self.materials = []
        #: The texture each material names, index-aligned with `materials`.
        #: `""` where a material carries no texture — a real state, and
        #: distinct from one whose name could not be read.
        self.material_names = []
        #: `{atomic index: [texture name]}`, so a mesh can be given the
        #: material its own geometry declares rather than the car's whole set.
        self.atomic_materials = {}
        #: `{atomic offset: the header's name for it}` — see `_atomic_roles`.
        self.roles = {}
        #: `[(role, atomic offset, geometry offset or None)]` in clump-list
        #: order, **including atomics with no geometry of their own**. Three
        #: of a car's four wheel slots are exactly that, and dropping them
        #: would hide the hierarchy this field exists to report.
        self.atomic_roles = []
        #: PS2: `{role: the 4x3 frame of that atomic, None for the identity}`.
        self.frames = {}
        #: `{material offset: header slot name}` for the three the header
        #: names by role.
        self.material_roles = {}
        self.instance_offset = None
        self.undecoded_reason = ""

    @property
    def resolved(self):
        return self.base is not None

    def offset_of(self, pointer):
        if not pointer or self.base is None:
            return None
        off = pointer - self.base
        return off if 0 <= off < len(self.blob) else None

    def rel(self, pointer):
        got = self.offset_of(pointer)
        return got if got is not None else -1

    def decoded(self):
        return [m for m in self.meshes if m.block is not None]

    def vertex_count(self):
        return sum(len(m.block.vertices) if isinstance(m.block, mesh_mod.Mesh)
                   else ps2mesh.vertex_count(m.block) for m in self.decoded())

    def num_wheels(self):
        return len(self.wheels)

    def _asdict(self):
        return {"base": self.base, "atomics": self.atomics,
                "meshes": len(self.meshes), "wheels": len(self.wheels)}

    def __repr__(self):
        return "RaceCar(%d atomics, %d meshes, %d wheels)" % (
            self.atomics, len(self.meshes), len(self.wheels))


def _header_pointers(blob, endian):
    """Every pointer slot the header declares, in order, with its name."""
    out = collections.OrderedDict()
    shift = 4 if endian == ">" else 0
    if shift:
        out["texture_dictionary"], = struct.unpack_from(">I", blob, 0)
    named = (("clump", OFF_CLUMP), ("clump_lod", OFF_CLUMP_LOD),
             ("body", OFF_BODY_ATOMIC))
    for name, at in named:
        out[name], = struct.unpack_from(endian + "I", blob, at + shift)
    for i in range(NUM_WHEEL_SLOTS):
        out["wheel%d" % i], = struct.unpack_from(
            endian + "I", blob, OFF_WHEEL_ATOMICS + shift + 4 * i)
    for name, at in (("body_lod", OFF_BODY_LOD_ATOMIC),
                     ("shiny_coloured", OFF_SHINY_COLOURED),
                     ("shiny", OFF_SHINY), ("glass", OFF_GLASS),
                     ("tags", OFF_TAGS), ("corona_tags", OFF_CTAGS),
                     ("sub_bbox", OFF_SUB_BBOX)):
        out[name], = struct.unpack_from(endian + "I", blob, at + shift)
    return out


#: The header slots that name an **atomic**. The rest name clumps, materials
#: or tag arrays, and joining those to the atomic list would be a category
#: error rather than a miss.
ATOMIC_SLOTS = ("body", "body_lod") + tuple("wheel%d" % i
                                            for i in range(NUM_WHEEL_SLOTS))

#: The header slots that name a **material by its role**. Reading these is
#: what lets a material be called `glass` rather than by whatever texture it
#: happens to carry — `pGlassMaterial` names no texture at all on `BUS.PC1`.
MATERIAL_SLOTS = ("shiny_coloured", "shiny", "glass")

#: `RpMaterial +28`, the number of the pipeline `CPowerPipe` draws it with.
#: The painted one is `pShinyColouredMaterial`'s, on every car of both
#: platforms; glass names no texture, because the engine puts its own on it
#: (`codecs.rwgeometry.GLASS_TEXTURE`).
MATERIAL_PIPELINE = 28
PIPELINE_PAINTED = 1
PIPELINE_GLASS = 4
#: The one address a held GameCube car's material points at outside its file:
#: the shared underside texture the engine had loaded when the car was built.
#: All 27 cars and the traffic library state the same address, and the PS2
#: twin of the traffic library holds `undersde` there (`codecs.gctra`).
GC_UNDERSIDE_TEXTURE = 0x81345AD0
#: The shared underside texture's name, and the one a PS2 car's file has in
#: its place, 16 by 16 pixels. `LoadRaceCar` gives every material of the body
#: to `_ReplaceUndersideTexture`, which compares the name and puts in the
#: underside that the traffic system loaded [decoded: 0x1E5338 and 0x1E5EC0 of
#: the 2001-09-12 prototype, which has symbols; 0x1DBC30 of `SLUS_203.07`,
#: 0x1DBFC0 of `SLES_504.45`]. Only bodies have it, and on as many triangles as
#: the same car has `undersde` on GameCube.
UNDERSIDE_TEXTURE = "undersde"
PS2_UNDERSIDE_STAND_IN = "dummy"


def _material_role(car, pointer):
    """The header's name for this material, or `""`.

    `pShinyColouredMaterial`, `pShinyMaterial` and `pGlassMaterial` are three
    of the thirteen live pointer slots, and on `BUS.PC1` they resolve to
    `RpMesh[0].material` and `RpMesh[8].material` exactly. A material the
    header does not name is ordinary bodywork, which is a state and not a
    failure to identify one.
    """
    if not pointer:
        return ""
    for name in MATERIAL_SLOTS:
        if car.pointers.get(name) == pointer:
            return name
    return ""


def _atomic_roles(car):
    """`{atomic offset: the header's name for it}`.

    **The vehicle hierarchy is stated in the file and nothing consumed it.**
    `RaceCarHeader` holds `pBodyAtomic`, `pWheelAtomics[10]` and
    `pBodyLODAtomic`; the clump's circular atomic list holds the same objects.
    Joining them is one dictionary lookup, and it is exact: **1,128 of 1,128
    atomics across 189 corpus files are named by a header slot, with none left
    over and none matching twice.**

    Before this the SDK read both halves and joined neither, so a bus body was
    `clump.1.0` — a sequential counter over atomics that happened to carry
    geometry, which does not even index the clump's list.
    """
    out = {}
    for name in ATOMIC_SLOTS:
        ptr = car.pointers.get(name)
        if not ptr:
            continue
        at = car.offset_of(ptr)
        if at is not None:
            out[at] = name
    return out


def _solve_base(blob, endian):
    """`(base, reason)` for one byte order, or `(None, why)`.

    The first object sits `FIRST_OBJECT` bytes in on every corpus file, so the
    lowest live pointer minus that is the candidate — and it is **checked**,
    not assumed. A base that leaves any header pointer outside the file is
    rejected, which is what makes this usable as the byte-order test too.
    """
    if len(blob) < HEADER_SIZE + (4 if endian == ">" else 0):
        return None, "file is shorter than a RaceCarHeader"
    live = [p for p in _header_pointers(blob, endian).values() if p]
    if not live:
        return None, "the header names no objects"
    base = min(live) - (176 if endian == ">" else FIRST_OBJECT)
    if endian == ">":
        slots = _header_pointers(blob, endian)
        for name, kind in (("texture_dictionary", 6), ("clump", 2), ("clump_lod", 2)):
            at = slots[name] - base
            if not 0 <= at < len(blob) or blob[at] != kind:
                return None, "GameCube %s does not resolve to its native RenderWare type" % name
    outside = [p for p in live if not 0 <= p - base < len(blob)]
    if outside:
        return None, ("%d of %d header pointers do not address this file at "
                      "base 0x%08X" % (len(outside), len(live), base))
    return base, ("base 0x%08X, from %d header pointers all resolving"
                  % (base, len(live)))


def byte_order(blob):
    """`"<"`, `">"` or None — decided by which one makes the header resolve.

    **The file settles it, not `ctx.platform`.** 162 corpus files are
    little-endian and 54 are big-endian; the second group is the GameCube
    build, whose pointers are MEM1 addresses. A header read in the wrong order
    produces pointers in the gigabytes, so the test is decisive rather than
    marginal.
    """
    for endian in ("<", ">"):
        base, _why = _solve_base(blob, endian)
        if base is not None:
            return endian
    return None


@register
class PcfCodec(Codec):
    name = "pcf"
    ext = (".pc1", ".pc2", ".pcf", ".ac2", ".ac3", ".ac4")
    platform = "any"
    schema = "RaceCarHeader"
    claims = CLAIMS
    round_trip_proven = True
    writer_scope = ("Source-bound native no-edit reencoding and reparse proved for all 540 held "
                    "RaceCarHeader vehicles: 378 PS2 + 162 GC, six extensions, exact source hashes "
                    "in frontier-closure/b1-b2/PCF-ALL-IDENTITY.json. PS2 additionally accepts fixed-topology "
                    "body/LOD positions within original boxes. GC accepts the same body/LOD positions plus "
                    "any mesh's UVs, written in place into the compact GX arrays (pcfwrite.GcPlan; 162-file "
                    "mutation read-back in frontier-expansion/gc/GC-NATIVE-EDIT-POPULATION.json). Wheel "
                    "positions, PS2 UVs, normals, topology, relayout, textures, damage and gameplay owners "
                    "are carried or refused; unsupported native layouts refuse. No runtime certification.")

    def sniff(self, blob):
        """Content check. **Four conditions, all measured from the header.**

        Solving the base is necessary and nowhere near sufficient: a 256-byte
        file of `00 01 02 03` repeated makes every header word identical and
        non-zero, so `min(live) - 144` puts all of them at offset 144 and the
        bounds test passes. `test_explorer_gui` caught exactly that — a
        deliberately unrecognisable file being claimed — which is what that
        test is for.

        > **Rewritten 2026-08-06, and the version it replaces was the fourth
        > occurrence of *a codec may not refuse what it parses*.** It read
        > `len(blob) < AI_CAR_SIZE` — a 307,200-byte floor, with a docstring
        > asserting *"every corpus file is exactly 307,200 or 512,000 bytes"*.
        > That was true of the **216** vehicles the corpus held when it was
        > written and false of the **540** it holds now: the AI and LOD
        > variants run 133 KB-305 KB, so the sniff **refused 351 of the files
        > its own `parse()` reads**. Every Generation 0 vehicle was therefore
        > unidentifiable by content, and `.ac3` — an extension the project
        > documents as meaning two things — could only ever be shown as one.
        > `a-size-floor-is-a-claim` and `a-corpus-count-is-not-a-specification`,
        > together.

        The floor is gone. What replaces it are two facts about a
        `RaceCarHeader`'s **pointer slots**, both measured over every vehicle
        in the corpus rather than chosen to exclude a fixture:

          * **A real header names at least 13 distinct objects.** The
            distribution over 462 corpus vehicles is exactly `{13: 30,
            14: 402, 16: 30}` — never fewer. Files that pass the base solve
            and are not vehicles score 1, 2, 3, 5, 6 or 20.
          * **A real header *reuses* slots, so it never names 20.** There are
            20 pointer slots; wheels share atomics and `pClumpLOD` commonly
            equals `pClump`, so a vehicle is always short of the maximum.
            `gametext.bin` and `menutext.bin` score exactly 20 — twenty
            unrelated words that happen to resolve — and are the reason this
            is a band and not a floor.

        Measured after the change: **0 files outside `ext` are claimed**, where
        dropping the floor alone claimed 65 and adding only a `wheelRadius`
        test still claimed 19.
        """
        endian = byte_order(blob)
        if endian is None:
            return False
        slots = _header_pointers(blob, endian)
        live = [p for p in slots.values() if p]
        distinct = len(set(live))
        if not MIN_DISTINCT_OBJECTS <= distinct < len(slots):
            return False
        # `wheelRadius` is a length in engine units, and a header read out of
        # unrelated bytes puts an exponent there. Kept as a plausibility bound
        # rather than a range fitted to the corpus: the largest corpus vehicle
        # is a lorry.
        radius, = struct.unpack_from(endian + "f", blob, OFF_WHEEL_RADIUS + (4 if endian == ">" else 0))
        return 0.0 < radius < MAX_WHEEL_RADIUS

    # -- parse ---------------------------------------------------------------
    def parse(self, blob, ctx=None):
        endian = byte_order(blob)
        if endian is None:
            _base, why = _solve_base(blob, "<")
            raise BinaryError(
                "not a Generation 0 PS2 vehicle: %s (and the same in the "
                "other byte order)" % why,
                offset=OFF_CLUMP, path="pcf/RaceCarHeader")
        car = RaceCar(blob, endian)
        car.platform = "gc" if endian == ">" else "ps2"
        car.base, car.base_reason = _solve_base(blob, endian)
        car.pointers = _header_pointers(blob, endian)
        shift = 4 if endian == ">" else 0
        car.physics_bbox = struct.unpack_from(endian + "6f", blob,
                                              OFF_PHYSICS_BBOX + shift)
        car.model_bbox = struct.unpack_from(endian + "6f", blob,
                                            OFF_MODEL_BBOX + shift)
        car.model_tagged, = struct.unpack_from(endian + "i", blob,
                                               OFF_MODEL_TAGGED + shift)
        car.wheel_radius, = struct.unpack_from(endian + "f", blob,
                                               OFF_WHEEL_RADIUS + shift)
        for i in range(NUM_WHEEL_SLOTS):
            ptr = car.pointers["wheel%d" % i]
            if not ptr:
                continue
            at = car.offset_of(ptr)
            car.wheels.append(Wheel(i, at, self._geometry_of(car, at)))
        car.roles = _atomic_roles(car)
        for name in ("clump", "clump_lod"):
            self._read_clump(car, car.pointers[name], name)
        return car

    def _geometry_of(self, car, atomic_offset):
        if atomic_offset is None:
            return None
        ptr, = struct.unpack_from(car.endian + "I", car.blob,
                                  atomic_offset + ATOMIC_GEOMETRY)
        return car.offset_of(ptr)

    def _read_clump(self, car, pointer, group):
        """Walk one clump's circular atomic list, reading each geometry.

        The same walk `codecs/pss.py` does for Generation 0 scenery, because it
        is the same engine and the same list. It is duplicated rather than
        shared only because the two codecs resolve pointers differently; if a
        third caller appears, the walk moves to `model.rwinstance`.
        """
        blob, e = car.blob, car.endian
        start = car.offset_of(pointer)
        if start is None:
            return
        head = start + CLUMP_ATOMIC_LIST
        ptr, = struct.unpack_from(e + "I", blob, head)
        seen = set()
        for _ in range(MAX_ATOMICS):
            link = car.offset_of(ptr)
            if link is None or link == head or link in seen:
                break
            seen.add(link)
            atomic = link - ATOMIC_IN_CLUMP_LINK
            if atomic < 0 or atomic + rwinstance.GEOMETRY_SIZE > len(blob):
                break
            if car.platform == "gc" and (blob[atomic] != 1 or atomic not in car.roles):
                car.read_refusals.append("GameCube clump member is not a header-owned RpAtomic")
                break
            gp, = struct.unpack_from(e + "I", blob, atomic + ATOMIC_GEOMETRY)
            geom = car.offset_of(gp)
            index = car.atomics
            role = car.roles.get(atomic, "")
            car.atomic_roles.append((role, atomic, geom))
            if car.platform == "ps2" and role:
                car.frames[role] = rwgcinstance.frame_transform(
                    blob, atomic, car.offset_of, e)
            if geom is not None:
                car.atomics += 1
                self._read_materials(car, geom, index)
                if car.platform == "gc":
                    self._read_gc(car, geom, gp, group, index, role, atomic)
                else:
                    self._read_instanced(car, geom, gp, group, index, role)
            ptr, = struct.unpack_from(e + "I", blob, link)
        if car.platform == "gc" and car.offset_of(ptr) != head:
            car.read_refusals.append("GameCube atomic list does not terminate at its own sentinel")
            car.undecoded_reason = car.read_refusals[-1]

    def _texture_name(self, car, material_offset):
        """`RpMaterial.texture -> RwTexture.name`, or "" if there is none.

        The material binds a name whether its raster is local or shared.
        images() decodes local platform rasters; dictionary resolution may
        supply only dependencies with a witnessed matching name.
        """
        blob, e = car.blob, car.endian
        ptr, = struct.unpack_from(e + "I", blob,
                                  material_offset + MATERIAL_TEXTURE)
        at = car.offset_of(ptr)
        if at is None or at + TEXTURE_SIZE > len(blob):
            if car.platform == "gc" and ptr == GC_UNDERSIDE_TEXTURE:
                return UNDERSIDE_TEXTURE
            return ""
        raw = blob[at + TEXTURE_NAME:at + TEXTURE_NAME + 32]
        return raw.split(bytes(1))[0].decode("ascii", "replace")

    def _worn_name(self, car, material_offset):
        """The texture the game draws this material with, by name."""
        name = self._texture_name(car, material_offset)
        if car.platform == "ps2" and name == PS2_UNDERSIDE_STAND_IN:
            return UNDERSIDE_TEXTURE
        return name

    def _draw_state(self, car, material_offset):
        """`(texture name, extras)` one material draws a mesh with."""
        from .rwgeometry import GLASS_TEXTURE, MESH_ROLE
        name = self._worn_name(car, material_offset)
        colour = tuple(c / 255.0 for c in
                       car.blob[material_offset + 4:material_offset + 8])
        pipeline, = struct.unpack_from(car.endian + "I", car.blob,
                                       material_offset + MATERIAL_PIPELINE)
        extras = {}
        if pipeline == PIPELINE_GLASS:
            name = name or GLASS_TEXTURE
            extras[MESH_ROLE] = "glass"
        if not name:
            extras[mesh_mod.TEXTURED] = False
        if not name or colour != (1.0,) * 4:
            extras[mesh_mod.MATERIAL_COLOUR] = colour
        if pipeline == PIPELINE_PAINTED:
            extras[mesh_mod.PAINTED] = True
        return name, extras

    def _read_materials(self, car, geom, index=None):
        blob, e = car.blob, car.endian
        mats, count = struct.unpack_from(e + "Ii", blob, geom + (rwgcinstance.MATERIAL_LIST if car.platform == "gc" else GEOM_MATLIST))
        at = car.offset_of(mats)
        if at is None or not 0 < count <= 256:
            return
        here = car.atomic_materials.setdefault(index, [])
        for i in range(count):
            if at + 4 * i + 4 > len(blob):
                break
            ptr, = struct.unpack_from(e + "I", blob, at + 4 * i)
            mo = car.offset_of(ptr)
            if mo is None or mo in car.materials:
                continue
            car.materials.append(mo)
            car.material_names.append(self._texture_name(car, mo))
        for i in range(count):
            if at + 4 * i + 4 > len(blob):
                break
            ptr, = struct.unpack_from(e + "I", blob, at + 4 * i)
            mo = car.offset_of(ptr)
            if mo is None:
                continue
            name = self._worn_name(car, mo)
            if name and name not in here:
                here.append(name)

    def _read_gc(self, car, geom, pointer, group, index, role, atomic):
        try:
            geometry = rwgcinstance.read(car.blob, geom, pointer, car.offset_of)
            car.transforms[index] = rwgcinstance.frame_transform(car.blob, atomic, car.offset_of)
            car.native_geometries.append(geometry)
            for entry in geometry.entries:
                mo = car.offset_of(entry.material)
                if mo is None:
                    raise BinaryError("GC mesh material does not resolve", offset=geom)
                material, state = self._draw_state(car, mo)
                car.material_roles.setdefault(mo, _material_role(car, entry.material))
                item = CarMesh(group, index, entry.index, entry.data, entry.span,
                               role=role, material=material, state=state)
                item.block = entry.mesh(item.label(), [material] if material else [])
                item.native = (geometry, entry)
                car.meshes.append(item)
        except BinaryError as exc:
            car.read_refusals.append(str(exc))
            car.undecoded_reason = str(exc)

    def _read_instanced(self, car, geom, pointer, group, index, role=""):
        blob, e = car.blob, car.endian
        if not rwinstance.is_persistent(blob, e, geom):
            return
        found = rwinstance.entries(blob, e, geom, pointer, car.rel, len(blob),
                                   offset=car.instance_offset)
        if found and car.instance_offset is None:
            car.instance_offset = rwinstance.solve_offset(
                blob, e, geom, pointer, car.rel, len(blob))
        # **A mesh's material is `RpMesh[i].material`, indexed by the same
        # `i`.** Giving each mesh the atomic's whole list is what made a body
        # arrive in Blender as one object named after its first material.
        per_mesh = rwinstance.mesh_materials(blob, e, geom, car.rel)
        for entry in found:
            # `None` means this mesh's own material could not be resolved;
            # `""` means it resolved and **names no texture**, which is a real
            # state (`pGlassMaterial` is exactly that on every car measured).
            # Collapsing the two would send a caller looking for a decode bug
            # where the file is simply saying "flat colour".
            material, state = None, None
            if entry.index < len(per_mesh):
                mo = car.offset_of(per_mesh[entry.index])
                if mo is not None:
                    material, state = self._draw_state(car, mo)
                    car.material_roles.setdefault(
                        mo, _material_role(car, per_mesh[entry.index]))
            item = CarMesh(group, index, entry.index, entry.data, entry.span,
                           role=role, material=material, state=state)
            car.meshes.append(item)
            # **GameCube's instanced payload is a GX display list**, not a DMA
            # chain, so the walk is only attempted on the byte order that
            # implies PS2. Trying anyway would report a refusal about a format
            # nobody claimed to read.
            if car.platform != "ps2":
                car.undecoded_reason = (
                    "GameCube instanced geometry is a GX display list; this "
                    "codec reads the PS2 DMA form only")
                continue
            try:
                # **A Generation 0 car's chain is `ref` tags, and its vertex
                # arrays sit past the chain's own `ret`.** So the walk needs the
                # load base to follow ADDR, and `offset_of` is where this codec
                # already keeps it. Reading those transfers inline instead --
                # which is what every caller got before `resolve` existed — put
                # **11.57% of decoded positions outside the car's own
                # `modelBBox`** against **0.00%** resolved, on 43,866 positions.
                # It stayed hidden because the wrong bytes are mostly VIF codes
                # and packed normals, which read as denormals near zero and sit
                # comfortably inside a car-sized box.
                item.block = ps2dma.walk(blob, entry.data, entry.span,
                                         path="pcf/%s" % item.label(),
                                         resolve=car.offset_of)
            except BinaryError as exc:
                car.undecoded_reason = str(exc)

    # -- spans ---------------------------------------------------------------
    def spans(self, car, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob))
        led.own(0, HEADER_SIZE + (4 if car.platform == "gc" else 0), "pcf/RaceCarHeader", grade=provenance.OBS,
                claim="pcf.header")
        for item in car.meshes:
            led.own(item.data, item.span,
                    "pcf/%s/%s" % (item.label(), "gx" if car.platform == "gc" else "dma"), grade=provenance.OBS,
                    claim="pcf.geometry")
        for gi, native in enumerate(car.native_geometries):
            for at, size, kind in native.arrays:
                led.own(at, size, "pcf/gcGeometry[%d]/attribute[%d]" % (gi, kind),
                        grade=provenance.OBS, claim="pcf.geometry")
        for i, at in enumerate(car.materials):
            if at + MATERIAL_SIZE <= len(blob):
                led.own(at, MATERIAL_SIZE, "pcf/material[%d]" % i,
                        grade=provenance.OBS, claim="pcf.header")
        return led.seal(reason=spans_mod.NOT_MODELLED,
                        owner="pcf/(unmodelled)")

    # -- validate ------------------------------------------------------------
    def validate(self, car, ctx=None):
        c = Checker(self.name)
        c.error(car.resolved, "BASE_UNRESOLVED",
                "the load base could not be solved: %s" % car.base_reason,
                claim="pcf.base")
        if not car.resolved:
            return c.done()
        c.warn(car.atomics > 0, "NO_ATOMICS",
               "the header names a clump and the atomic list yielded nothing",
               claim="pcf.header")
        c.warn(0 < len(car.wheels) <= NUM_WHEEL_SLOTS, "WHEEL_COUNT",
               "%d wheel atomics of %d slots" % (len(car.wheels),
                                                 NUM_WHEEL_SLOTS),
               claim="pcf.header")
        # **The car's own bounding box is the oracle**, exactly as it is for a
        # `.rcx`: every decoded position must lie inside the box the header
        # declares. A wrong base or a wrong stride fails this immediately.
        # **Two questions, and only the first one has an answer of zero.**
        #
        # This was a single WARN reading `99.448%` for two sprints, and the
        # 0.552% was filed as an unexplained decode defect (T207). It was the
        # DMA `ref` tag: a Generation 0 car's chain names its vertex arrays by
        # address and `bin.ps2dma` read them inline, which put **11.57%** of
        # decoded positions in the wrong place. Most of those landed *inside*
        # the box — the wrong bytes are VIF codes and packed normals, denormals
        # near zero — so the box only ever saw the tail of its own fault.
        #
        # Split, because what is left is a different thing:
        #
        #   not a coordinate  NaN or a magnitude no vehicle spans. Nothing can
        #                     make this a property of the file, so it is an
        #                     ERROR. **0 of 1,616,868** over 378 PS2 vehicles.
        #   outside the box   finite, plausible, and past the declared extent.
        #                     **30 of 1,616,868 (0.00186%)** — every one in
        #                     `COMPACT.AC2/AC3/AC4` of the 2001-09-12 PS2
        #                     prototype, one car in its three detail slots,
        #                     exceeding by **0.0046 engine units beyond the
        #                     margin: 0.13% of the car's longest axis**. A
        #                     wrong base or stride misses by whole car lengths,
        #                     so this is a LOD body slightly larger than the box
        #                     authored for it, and failing a build over 5 cm
        #                     would be the tolerance being used as a cudgel.
        wild, outside, total = self._outside_model_box(car)
        c.error(not wild, "VERTEX_NOT_A_COORDINATE",
                "%d of %d decoded positions are NaN or beyond %g; a structural "
                "bit pattern read as a float means the base, the stride or a "
                "reference tag's ADDR is being read wrongly"
                % (wild, total, COORD_LIMIT), claim="pcf.geometry")
        c.warn(outside == 0, "VERTEX_OUTSIDE_BBOX",
               "%d of %d decoded vertices lie outside modelBBox (%.4f%%); the "
               "corpus rate is 30 of 1,616,868 and all of them are one "
               "prototype's LOD body exceeding by 0.13%% of its own length"
               % (outside, total, 100.0 * outside / max(1, total)),
               claim="pcf.geometry")
        if car.platform == "ps2":
            overrun = [m for m in car.decoded()
                       if m.block.consumed > m.block.size]
            c.error(not overrun, "VIF_OVERRUN",
                    "%d DMA block(s) read past their resource entry"
                    % len(overrun), claim="pcf.geometry")
            # **The chain says where it ends; `RwResEntry` only says how much
            # was allocated.** A chain that runs out of bytes without meeting
            # its own terminator was entered at the wrong offset.
            loose = [m for m in car.decoded() if not m.block.terminated]
            c.error(not loose, "CHAIN_NOT_ENDED",
                    "%d chain(s) reached the end of their allocation without "
                    "a terminating DMA tag: %s"
                    % (len(loose), ", ".join(m.label() for m in loose[:4])),
                    claim="pcf.geometry")
            unresolved = sum(m.block.unresolved for m in car.decoded())
            c.error(not unresolved, "REFERENCE_UNRESOLVED",
                    "%d reference-tag transfer(s) name an address outside this "
                    "file, so their vertex arrays were not read. Reading the "
                    "bytes after the tag instead is what this codec used to do"
                    % unresolved, claim="pcf.geometry")
        else:
            c.error(not car.read_refusals, "GAMECUBE_NATIVE_REFUSED",
                    "; ".join(car.read_refusals) or "Native GX owners and lists validated.",
                    claim="pcf.geometry")
        c.unmodelled(max(0, len(car.blob) - self._semantic(car)),
                     "RenderWare object headers, tags, texture rasters and "
                     "the slack in each resource entry's allocation")
        return c.done()

    def _semantic(self, car):
        return (HEADER_SIZE + (4 if car.platform == "gc" else 0)
                + sum(m.span for m in car.meshes)
                + sum(size for g in car.native_geometries for _, size, _ in g.arrays)
                + MATERIAL_SIZE * len(car.materials))

    def _outside_model_box(self, car):
        """`(not a coordinate, outside the box, total)` decoded vertices.

        Two counts, because they are two findings. A NaN or a magnitude no
        vehicle spans cannot be a property of the file under any layout; a
        finite position past the declared extent can be, and measurably is on
        exactly one prototype car.
        """
        if not car.model_bbox:
            return 0, 0, 0
        sup = car.model_bbox[0:3]
        inf = car.model_bbox[3:6]
        lo = [min(a, b) for a, b in zip(sup, inf)]
        hi = [max(a, b) for a, b in zip(sup, inf)]
        margin = 0.05
        wild = bad = total = 0
        for item in car.decoded():
            m = (item.block if isinstance(item.block, mesh_mod.Mesh) else
                 ps2mesh.build_mesh(car.blob, item.block, car.endian,
                                    colour_carries_adc=False, lit=True))
            if m is None:
                continue
            for v in m.vertices:
                total += 1
                if any(x != x or abs(x) > COORD_LIMIT for x in v):
                    wild += 1
                    continue
                for k in range(3):
                    if not lo[k] - margin <= v[k] <= hi[k] + margin:
                        bad += 1
                        break
        return wild, bad, total

    # -- outline -------------------------------------------------------------
    def outline(self, car, ctx=None):
        root = OutlineNode(
            "RaceCarHeader", kind=outline_mod.CONTAINER, offset=0,
            size=HEADER_SIZE, grade=provenance.OBS, claim="pcf.header",
            detail="%s, %d atomics, %d wheels"
                   % (car.platform, car.atomics, len(car.wheels)),
            fields=[
                ("base", "0x%08X" % (car.base or 0)),
                ("byte order", "little" if car.endian == "<" else "big"),
                ("atomics", car.atomics),
                ("wheels", len(car.wheels)),
                ("wheel radius", round(car.wheel_radius, 4)),
                ("materials", len(car.materials)),
                ("instanced meshes", len(car.meshes)),
                ("model bbox", " ".join("%.2f" % v
                                        for v in car.model_bbox or ())),
            ], obj=car)
        for item in car.meshes:
            root.add(OutlineNode(
                "instanced mesh %s" % item.label(),
                kind=outline_mod.LEAF, offset=item.data, size=item.span,
                grade=provenance.OBS, claim="pcf.geometry",
                detail=((item.block.summary() if isinstance(item.block, mesh_mod.Mesh)
                         else ps2mesh.describe(item.block)) if item.block is not None
                        else (car.undecoded_reason or "not decoded"))))
        return root

    # -- previews ------------------------------------------------------------
    def previews(self, car, ctx=None):
        out = {}
        scene = self.scene(car)
        if scene is not None and scene.meshes:
            out[preview.SCENE] = scene
        tracks = self.images(car)
        if tracks:
            out[preview.IMAGE] = tracks
        return out

    def _gc_images(self, car):
        from ..model import gcvehicleraster
        out, seen = [], set()
        forbidden = [(0, 140)]
        for g in car.native_geometries:
            forbidden.extend(((g.offset, g.offset + rwgcinstance.GEOMETRY_SIZE),
                              (g.resource, g.end)))
        for i, material in enumerate(car.materials):
            texture = car.offset_of(struct.unpack_from('>I', car.blob, material)[0])
            if texture is None or texture + 88 > len(car.blob):
                continue  # external texture owner remains external
            raster = car.offset_of(struct.unpack_from('>I', car.blob, texture)[0])
            if raster in seen:
                continue
            try:
                item = gcvehicleraster.descriptor(car.blob, raster, car.offset_of, forbidden)
                rgba = gcvehicleraster.rgba(car.blob, item)
            except (ValueError, struct.error):
                continue
            seen.add(raster)
            name = car.material_names[i] if i < len(car.material_names) else ''
            out.append(preview.ImageTrack(label=name or 'texture%d' % i,
                       width=item.width, height=item.height, rgba=rgba,
                       note='Local GameCube GX C8/CMPR skin; native source pixels, read-only.'))
        return self._distinct(out)

    @staticmethod
    def _distinct(tracks):
        """One entry per picture.

        Every PS2 car holds its skin twice, once for its body and once for its
        wheels, byte for byte the same on all 108 held cars. A second picture
        that differed under the same name would be listed, with a number.
        """
        out = []
        for track in tracks:
            twins = [t for t in out if t.label == track.label]
            if any(t.rgba == track.rgba for t in twins):
                continue
            if twins:
                track.title = track.label = "%s (%d)" % (track.label,
                                                         len(twins) + 1)
            out.append(track)
        return out

    def images(self, car):
        """The car's own skins. **A Generation 0 PS2 car carries its pixels.**

        This was not obvious and is worth stating: a Generation 0 *model*
        (`.dff`) stores texture names and nothing else, so `_project_model`
        has to search the whole build for the rasters. A Generation 0 *car*
        does not — its `RwTexture` resolves to an `RwRaster` **inside the same
        file**, 256x512 at 8 bpp on `BUS.PC1`, with both the pixels and the
        CLUT present. In that respect it is Generation 1's `.rcx`, not the
        `.dff` beside it.

        The decode is `model.pixels`' PS2 path unchanged, and the interleave
        evidence is the same: this is the form the loader has already unpacked,
        so `pixels_offset` addresses indices directly.
        """
        from ..model import pixels as px
        if car.platform == "gc":
            return self._gc_images(car)
        blob, e = car.blob, car.endian
        out, seen = [], set()
        for i, mo in enumerate(car.materials):
            name = car.material_names[i] if i < len(car.material_names) else ""
            ptr, = struct.unpack_from(e + "I", blob, mo + MATERIAL_TEXTURE)
            at = car.offset_of(ptr)
            if at is None or at + TEXTURE_SIZE > len(blob):
                continue
            rp, = struct.unpack_from(e + "I", blob, at)
            ro = car.offset_of(rp)
            if ro is None or ro + 52 > len(blob) or ro in seen:
                continue
            seen.add(ro)
            width, height, depth, _stride = struct.unpack_from(
                e + "4i", blob, ro + 12)
            pixels, palette = struct.unpack_from(e + "2I", blob, ro + 4)
            po, ao = car.offset_of(pixels), car.offset_of(palette)
            if not (width and height) or po is None or ao is None:
                continue
            if depth not in (4, 8):
                continue
            across, down = px.ps2_storage(width, height, depth)
            if po + across * down * depth // 8 > len(blob):
                continue
            out.append(preview.ImageTrack(
                label=name or "texture%d" % i, width=width, height=height,
                rgba=lambda po=po, ao=ao, w=width, h=height, d=depth:
                px.ps2_rgba(blob, po, ao, w, h, d),
                levels=preview.ps2_chain(blob, po, ao, width, height, depth),
                note="PS2 %d-bit indexed, palette at +%d, from the car's own "
                     "RwRaster. Evidence claim rwtex.ps2_pixels [SUP]."
                     % (depth, ao)))
        return self._distinct(out)

    def build(self, car, ctx=None):
        from . import pcfwrite
        if car.platform == "gc":
            if car.read_refusals or not car.native_geometries:
                raise pcfwrite.NotWritable("GameCube native writing needs a complete native read; incomplete reads are refused.")
            if car.position_edits:
                # Requested edits go through the same semantic plan as PS2;
                # only the compact GX array encoder differs (pcfwrite.GcPlan).
                return pcfwrite.emit(car, car.position_edits)
            control = self.parse(car.blob)
            for name in ("pointers", "model_bbox", "physics_bbox", "model_tagged", "wheel_radius", "transforms"):
                if getattr(car, name) != getattr(control, name):
                    raise pcfwrite.NotWritable("GameCube native writing carries %s unchanged." % name)
            if len(car.decoded()) != len(control.decoded()):
                raise pcfwrite.NotWritable("GameCube native writing cannot change mesh count.")
            for item, original in zip(car.decoded(), control.decoded()):
                for name in ("vertices", "normals", "uvs", "triangles", "materials", "colors"):
                    if getattr(item.block, name) != getattr(original.block, name):
                        raise pcfwrite.NotWritable("GameCube native writing carries %s unchanged." % name)
            return rwgcinstance.identity_emit(car.blob, control.native_geometries)
        return pcfwrite.emit(car, car.position_edits)

    def scene(self, car):
        from .rwgeometry import GLASS_TEXTURE
        scene = mesh_mod.Scene(name="race car")
        for item in car.decoded():
            # **This mesh's own material, from its own `RpMesh`.** It used to
            # be the atomic's whole list, so every mesh of a body claimed
            # every material the body uses and took its name from the first.
            if item.material is None:
                names = car.atomic_materials.get(item.atomic_index) or []
            else:
                names = [item.material] if item.material else []
            m = (item.block if isinstance(item.block, mesh_mod.Mesh) else
                 ps2mesh.build_mesh(car.blob, item.block, car.endian,
                                   name=item.label(), materials=names,
                                   # RenderWare's stock pipeline, not
                                   # Criterion's — see `ps2mesh.adc_flags`.
                                   colour_carries_adc=False, lit=True))
            if m is not None and m.vertices:
                if item.role == "body_lod" and "body" in car.roles.values():
                    item.state[mesh_mod.ALTERNATE] = mesh_mod.DISTANT
                mi = scene.add_mesh(m)
                # A skin's alpha is no opacity: with it the bus is a ghost and
                # every door has slits. GameCube takes the alpha from the
                # vertex [decoded: GBOE `main.dol` 0x800BF764], and only the
                # pictures of its lower-detail cars still have one.
                for name in m.materials:
                    if name and name != GLASS_TEXTURE:
                        scene.material_alpha[name] = ("OPAQUE", .5)
                for role, transform in self._placements(car, item):
                    scene.place(mi, transform=transform,
                                label="%s/mesh%d" % (role or item.group,
                                                     item.mesh_index),
                                mesh_extras=dict(item.state, **{
                                    # What `classify.PCF_KINDS` is keyed on.
                                    "srcsdk.object_role":
                                        "wheel" if role.startswith("wheel")
                                        else role,
                                    "srcsdk.pcf_group": item.group,
                                    "srcsdk.pcf_atomic": item.atomic_index,
                                    "srcsdk.pcf_mesh": item.mesh_index,
                                    "srcsdk.pcf_role": role}))
        return scene

    @staticmethod
    def _placements(car, item):
        """`[(role, transform)]`: where this mesh is drawn.

        A PS2 car stores one wheel. Its other wheel atomics hold a frame and
        no geometry, and the engine gives them the first one's, so the wheel
        is drawn at each of them; the GameCube car stores all of them and
        needs no such step.

        **Each PS2 wheel frame is half a turn from how the wheel is seen**
        [measured, 38 wheels of 9 cars]: drawn as stated, the rims face the
        car, and a wheel reaches as far out as the same wheel of the GameCube
        car reaches in. So it is turned about its upright axis.
        """
        if car.platform != "ps2":
            return [(item.role, car.transforms.get(item.atomic_index))]
        if not item.role.startswith("wheel"):
            return [(item.role, car.frames.get(item.role))]
        out = [(item.role, _half_turn(car.frames.get(item.role)))]
        out.extend((role, _half_turn(car.frames[role]))
                   for role, _atomic, geometry in car.atomic_roles
                   if geometry is None and role.startswith("wheel"))
        return sorted(out, key=lambda row: row[0])


def _half_turn(frame):
    """A frame turned by 180 degrees about its own upright axis."""
    if frame is None:
        return None
    return tuple(-v if k in (0, 1, 2, 6, 7, 8) else v
                 for k, v in enumerate(frame))


def capability(car):
    """Per-file support: inspected native records do not imply drawable meshes."""
    from ..model import assetcapability as ac
    from . import pcfwrite
    cap = ac.Capability("pcf", "burnout1-" + car.platform,
                        title="Burnout", platform=car.platform)
    decoded = car.resolved
    inspected = decoded and bool(car.roles or car.wheels)
    projected = inspected and not car.read_refusals and bool(PcfCodec().scene(car).meshes)
    writable, why = pcfwrite.writable(car)
    boundary = (car.undecoded_reason or "GameCube native geometry did not produce a complete drawable scene."
                if car.platform == "gc" else
                car.undecoded_reason or "No semantic vehicle geometry was decoded.")
    cap.reach(ac.IMPORT, True)
    cap.reach(ac.DECODE, decoded, "" if decoded else car.base_reason)
    cap.reach(ac.INSPECT, inspected, "" if inspected else "No resolved atomic records.")
    cap.reach(ac.PROJECT, projected, "" if projected else boundary)
    cap.reach(ac.EDIT, writable, "" if writable else (boundary if not projected else why))
    identity = car.platform == "gc" and projected
    cap.reach(ac.EXPORT, writable or identity,
              "Identity-only native array/GX reencoding; semantic edits are refused." if identity
              else "" if writable else (boundary if not projected else why))
    cap.reach(ac.ROUND_TRIP, writable or identity,
              "Native compact-GX identity route; headers, texture rasters and other unmodeled owners are carried." if identity
              else "" if writable else (boundary if not projected else why))
    cap.reach(ac.RUNTIME, False, "No native runtime observation for this authoring route.")
    cap.declare("body positions", ac.AUTHORED if writable else ac.STRUCTURAL if projected else ac.UNREAD,
                "Fixed topology, original model box; wheels and other attributes are carried." if writable
                else "Decoded compressed arrays; GameCube semantic edits have no return route." if projected
                else boundary)
    cap.declare("native render payload", ac.STRUCTURAL if projected else ac.UNREAD,
                (("GC native GX lists and compressed attribute arrays" if car.platform == "gc"
                  else "PS2 DMA/VIF") if projected else boundary))
    return cap
