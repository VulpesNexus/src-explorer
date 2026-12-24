"""srcsdk.model.props — `PROPINST.DAT`, a Generation 2/3 track's placed props.

**Read from the executable, not from the bytes.** `CB4PropManager::Prepare`
(`0x2b43b0`, Burnout Revenge 2005-07-14) composes the path with
`CB4TrackList::CreateTrackPathFromID`, queues it through
`CB4AsyncDataLoader::QueueLoadRequest`, and hands the loaded block to
`CB4TrackPropData::FixUp` at `0x243610`:

    lw   v1, 8(s1)         ; mpaPropInstances
    lw   a0, 12(s1)        ; mpaPropMatrices
    lw   a1, 16(s1)        ; mpaPropSetMetaData
    lw   v0, 20(s1)        ; mpaRouteMetaData
    addu v1, v1, s1        ; += this
    ...
    jal  FixUp__15CB4PropInstance   ; x mu16NumTotalProps, stride 80
    jal  FixUp__18CB4PropSetMetaData ; x mu16NumPropSets,  stride 4

so **every offset is relative to the record**, which sits at offset 0, and the
two strides are the loader's own loop increments. The header the debug database
declares matches the bytes field for field on **1,028 of 1,028** corpus files.

    CB4TrackPropData                                 sizeof = 32
      +0   muVersionNumber     RwUInt32     2 little-endian, 3 big-endian
      +4   muDataSize          RwUInt32     the file's own length
      +8   mpaPropInstances    -> CB4PropInstance[mu16NumTotalProps]
      +12  mpaPropMatrices     -> CB4InstanceData[]
      +16  mpaPropSetMetaData  -> CB4PropSetMetaData[mu16NumPropSets]
      +20  mpaRouteMetaData    -> mu8NumRoutes entries
      +24  mu16NumTotalProps   RwUInt16
      +26  mu16NumPropSets     RwUInt16
      +28  mu16NumTrackProps   RwUInt16
      +30  mu8NumRoutes        RwUInt8

A prop is a **sphere, a matrix index, a type index and a state** — it carries
no transform of its own. `CB4InstanceData` is the transform, and it is a matrix
with a color packed into the fourth component of each row
(`mRightAndRed`, `mUpAndGreen`, `mAtAndBlue`, `mPosAndSomething`), which is
where a Generation 2/3 track keeps its per-instance tint.

Stdlib-only.
"""
import collections
import struct

from ..core import provenance

HEADER_BYTES = 32
PROP_BYTES = 80              # CB4PropInstance
INSTANCE_BYTES = 64          # CB4InstanceData
PROP_SET_BYTES = 4           # CB4PropSetMetaData

#: Version words a corpus file carries. 2 is every little-endian file and 3
#: every big-endian one, which makes the pair a byte-order witness as well as a
#: revision: **806 and 222 of 1,028.**
VERSIONS = (2, 3)

#: A count no track exceeds. Its only job is to reject a file that is not one.
MAX_PROPS = 1 << 16


class PropError(Exception):
    """These bytes are not a `CB4TrackPropData`."""

    def __init__(self, message, offset=None):
        Exception.__init__(self, message)
        self.message = message
        self.offset = offset


#: One placed prop. `matrix` is the resolved `CB4InstanceData` transform.
Prop = collections.namedtuple(
    "Prop", "index type_index state matrix_index sphere position colour")

#: One prop set — a contiguous run of the instance array, which is how a
#: detour swaps a group of props in and out.
PropSet = collections.namedtuple("PropSet", "index start count")


class PropData(object):
    """A parsed `PROPINST.DAT`."""

    __slots__ = ("blob", "endian", "version", "data_size", "instances_at",
                 "matrices_at", "sets_at", "routes_at", "n_props", "n_sets",
                 "n_track_props", "n_routes")

    def __init__(self):
        self.blob = b""
        self.endian = "<"
        self.version = 0
        self.data_size = 0
        self.instances_at = self.matrices_at = 0
        self.sets_at = self.routes_at = 0
        self.n_props = self.n_sets = self.n_track_props = self.n_routes = 0

    @property
    def big_endian(self):
        return self.endian == ">"

    @property
    def n_detour_props(self):
        """Props beyond the track's own — a detour's, swapped in by route."""
        return max(0, self.n_props - self.n_track_props)

    def props(self, limit=0):
        """Every placed prop, with its transform resolved."""
        out = []
        total = self.n_props if not limit else min(limit, self.n_props)
        for i in range(total):
            at = self.instances_at + i * PROP_BYTES
            if at + PROP_BYTES > len(self.blob):
                break
            sphere = struct.unpack_from(self.endian + "4f", self.blob, at)
            m_index, type_index, state = struct.unpack_from(
                self.endian + "HBB", self.blob, at + 64)
            position, colour = self.transform(m_index)
            out.append(Prop(i, type_index, state, m_index, sphere,
                            position, colour))
        return out

    def transform(self, index):
        """`(position, colour)` for one `CB4InstanceData`, or `(None, None)`.

        The color rides in the fourth component of each row, which is what
        `mRightAndRed` / `mUpAndGreen` / `mAtAndBlue` say. `mPosAndSomething`
        names its own fourth component as unidentified and this reader does
        not guess at it either.
        """
        at = self.matrices_at + index * INSTANCE_BYTES
        if index < 0 or at + INSTANCE_BYTES > len(self.blob):
            return None, None
        m = struct.unpack_from(self.endian + "16f", self.blob, at)
        return tuple(m[12:15]), (m[3], m[7], m[11])

    def matrix(self, index):
        """The full 4x4 row-major transform, or None."""
        at = self.matrices_at + index * INSTANCE_BYTES
        if index < 0 or at + INSTANCE_BYTES > len(self.blob):
            return None
        return struct.unpack_from(self.endian + "16f", self.blob, at)

    def sets(self):
        out = []
        for i in range(self.n_sets):
            at = self.sets_at + i * PROP_SET_BYTES
            if at + PROP_SET_BYTES > len(self.blob):
                break
            start, count = struct.unpack_from(self.endian + "2H",
                                              self.blob, at)
            out.append(PropSet(i, start, count))
        return out

    def _asdict(self):
        return {"version": self.version, "props": self.n_props,
                "track props": self.n_track_props,
                "detour props": self.n_detour_props,
                "prop sets": self.n_sets, "routes": self.n_routes,
                "big_endian": self.big_endian}


def solve(blob, size=None):
    """Parse a `PROPINST.DAT`, or raise `PropError`.

    `size` defaults to `len(blob)` and exists so a caller holding a window can
    pass the true length — the same correction `gamedata.solve_header` needed,
    because `muDataSize` is the whole file and an identification window is not.
    """
    size = len(blob) if size is None else size
    if len(blob) < HEADER_BYTES:
        raise PropError("shorter than CB4TrackPropData", 0)
    for endian in ("<", ">"):
        version, data_size = struct.unpack_from(endian + "2I", blob, 0)
        if version not in VERSIONS or data_size != size:
            continue
        p = PropData()
        p.blob = blob
        p.endian = endian
        p.version = version
        p.data_size = data_size
        (p.instances_at, p.matrices_at, p.sets_at,
         p.routes_at) = struct.unpack_from(endian + "4I", blob, 8)
        (p.n_props, p.n_sets, p.n_track_props) = struct.unpack_from(
            endian + "3H", blob, 24)
        p.n_routes = struct.unpack_from(endian + "B", blob, 30)[0]
        if p.instances_at != HEADER_BYTES:
            raise PropError(
                "mpaPropInstances is %d; the instance array follows the "
                "32-byte record" % p.instances_at, 8)
        if not 0 <= p.n_props <= MAX_PROPS:
            raise PropError("mu16NumTotalProps is %d" % p.n_props, 24)
        for name, at in (("mpaPropMatrices", p.matrices_at),
                         ("mpaPropSetMetaData", p.sets_at),
                         ("mpaRouteMetaData", p.routes_at)):
            if not 0 <= at <= size:
                raise PropError("%s is %d, outside a %d-byte file"
                                % (name, at, size), 8)
        return p
    raise PropError(
        "muVersionNumber is not %s in either byte order, or muDataSize does "
        "not equal the file's length"
        % "/".join(str(v) for v in VERSIONS), 0)


def sniff(blob, size=None):
    """True when these bytes are a `CB4TrackPropData`."""
    try:
        solve(blob, size=size)
        return True
    except PropError:
        return False


def build(p):
    """Re-emit the file. Substituting: the header is repacked from the model
    and every byte past it is carried."""
    out = struct.pack(p.endian + "6I", p.version, p.data_size, p.instances_at,
                      p.matrices_at, p.sets_at, p.routes_at)
    out += struct.pack(p.endian + "3HB", p.n_props, p.n_sets,
                       p.n_track_props, p.n_routes)
    out += p.blob[len(out):HEADER_BYTES]
    return bytes(out) + p.blob[HEADER_BYTES:]


CLAIMS = (
    provenance.Claim(
        "props.root",
        "`PROPINST.DAT` is `CB4TrackPropData`: a version word, the file's own "
        "length, four record-relative offsets and four counts, all fixed up "
        "by `CB4TrackPropData::FixUp` at 0x243610, which adds `this` to each "
        "and walks the instances at stride 80 and the prop sets at stride 4.",
        provenance.OBS,
        builds=("Burnout Revenge (Prototype) (NTSC-U) (2005-07-14) (PS2)",),
        evidence="gen3_mdebug.sqlite CB4TrackPropData; SLUS_212.42 "
                 "disassembly; the header matches on 1,028 of 1,028 corpus "
                 "PROPINST.DAT",
        # Corrected 2026-11-12: this read `python -m srcsdk.tools.gameplaydump
        # --props <file>`. That tool has no such flag (it would take the flag
        # for a path) and reads GAMEDATA.BGD only. The module below reads and
        # rebuilds every held PROPINST.DAT.
        reproduce="python -m unittest srcsdk.tests.test_gen2_build -v",
        tier=provenance.DECLARED,
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        about="format:propinst/gen23"),
    provenance.Claim(
        "props.instance-carries-colour",
        "A prop carries no transform: `CB4PropInstance` is a 64-byte sphere, "
        "a matrix index, a type index and a state. The transform is "
        "`CB4InstanceData`, a matrix whose rows are named "
        "`mRightAndRed`, `mUpAndGreen`, `mAtAndBlue` and `mPosAndSomething` "
        "-- so a Generation 2/3 track's per-instance tint rides in the fourth "
        "component of each row.",
        provenance.OBS,
        evidence="gen3_mdebug.sqlite CB4PropInstance, CB4InstanceData",
        # Corrected 2026-11-12: this read `python -m srcsdk.tools.gameplaydump
        # --props <file>`. That tool has no such flag (it would take the flag
        # for a path) and reads GAMEDATA.BGD only. The module below reads and
        # rebuilds every held PROPINST.DAT.
        reproduce="python -m unittest srcsdk.tests.test_gen2_build -v",
        tier=provenance.DECLARED,
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        about="format:propinst/gen23"),
)
