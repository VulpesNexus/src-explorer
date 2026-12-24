"""Private stage-1 explicit native80 world variant; no PS2-shaped metadata."""
from dataclasses import dataclass
import hashlib
import struct

from .gcworldreader import B1_GC_NATIVE80, read_unit, UnsupportedLayout
from .mesh import Scene

READ_ONLY = ('GC native80 world geometry is read-only: collision, world metadata, '
             'texture residency, color rendering, and native writing are not established')


class UnsupportedMetadata(ValueError):
    pass


def matches(blob):
    return len(blob) >= 4 and bytes(blob[:4]) in (b'\xaf\x20\x00\x0b', b'\xaf\x22\x00\x0b')


@dataclass(frozen=True)
class Chunk:
    offset: int
    destination: int
    size: int
    kind: int
    state: int


@dataclass(frozen=True)
class UnitLocation:
    offset: int
    size: int
    native_offset: int


class GcNative80World:
    """Validated container locations; native geometry is validated on demand.

    No layout, PS2 units, material indices, collision methods, or ring aliases.
    iter_geometry() retains complete raw RGB/unknown/null record provenance.
    scene() is a projection only; it is not the full model or an authoring file.
    """
    platform = 'gc'
    generation = '0'
    profile = B1_GC_NATIVE80
    read_only_reason = READ_ONLY
    metadata_status = 'unresolved except measured chain/native geometry locations'

    def __init__(self, blob, chunks, locations):
        self.blob = bytes(blob)
        self.sha256 = hashlib.sha256(self.blob).hexdigest()
        self.chunks = tuple(chunks)
        self.unit_locations = tuple(locations)
        self.content_matches_measured_payload = self.sha256 == self.profile.measured_payload_sha256
        self.profile_selection = 'Candidate from header; not build authentication or native-layout acceptance'
        self.native_layout_status = 'not checked; geometry operations validate every unit'

    def iter_geometry(self):
        for loc in self.unit_locations:
            yield read_unit(self.blob, profile=self.profile, unit_offset=loc.offset,
                            unit_size=loc.size, native_offset=loc.native_offset)
        self.native_layout_status = 'all declared unit occurrences passed the selected layout'

    def scene(self):
        out = Scene('GC native80 streamed geometry only; colors/materials/world metadata incomplete')
        for got in self.iter_geometry():
            out.absorb(got.scene)
        return out

    def refuse_metadata(self, operation):
        raise UnsupportedMetadata('%s unavailable: %s' % (operation, READ_ONLY))

    def outline(self):
        from ..core.outline import OutlineNode, CONTAINER, RAW
        from ..core.provenance import OBS, UNK
        out = OutlineNode('GC native80 world; geometry-only', kind=CONTAINER,
                          offset=0, size=len(self.blob), grade=OBS,
                          detail='%d chunks; %d unit occurrences; %s' %
                          (len(self.chunks), len(self.unit_locations), READ_ONLY))
        for row in self.chunks:
            out.add(OutlineNode('chunk kind %d at 0x%X' % (row.kind, row.offset),
                                kind=RAW, offset=row.offset-16, size=16,
                                grade=OBS, detail='16-byte tag; destination 0x%X; %d bytes' %
                                (row.destination, row.size)))
        out.add(OutlineNode('Undecoded world metadata', kind=RAW, grade=UNK,
                            detail=self.metadata_status))
        return out

    def validate(self):
        from ..validate.framework import Checker
        check = Checker('psw')
        count = records = null = 0
        for got in self.iter_geometry():
            count += 1
            records += len(got.geometry['records'])
            null += sum(r['scene_mesh_index'] is None for r in got.provenance['records'])
        check.note('GC_GEOMETRY_ONLY', READ_ONLY)
        check.note('GC_NATIVE80_VALIDATED', '%d unit occurrences, %d records, %d null records; geometry layout only' %
                   (count, records, null))
        return check.done()


def parse(blob):
    """Walk the measured forward 16-byte tags without fixture location tables."""
    if not isinstance(blob, (bytes, bytearray, memoryview)):
        raise TypeError('world bytes must be bytes-like')
    blob = bytes(blob)
    if not matches(blob) or len(blob) < 2048:
        raise UnsupportedLayout('Not a complete measured GC world header')
    pos, tag = 2048, 2032
    chunks, locations = [], []
    while True:
        if tag < 0 or tag + 16 > len(blob):
            raise UnsupportedLayout('Truncated GC chain tag')
        loc, size, kind, state = struct.unpack_from('>4I', blob, tag)
        if loc == size == 0:
            if pos != len(blob):
                raise UnsupportedLayout('Early GC chain terminator')
            break
        if not size or size % 32 or loc % 32 or kind not in (1, 2, 3, 4) or state != 0:
            raise UnsupportedLayout('Unmeasured GC chunk alignment/kind/state')
        end = pos + size
        if end > len(blob):
            raise UnsupportedLayout('GC chunk beyond EOF')
        chunks.append(Chunk(pos, loc, size, kind, state))
        if kind == 4:
            if size < 96:
                raise UnsupportedLayout('GC unit too short')
            native = pos + struct.unpack_from('>I', blob, pos + 56)[0] - loc
            if not pos <= native <= end - 96:
                raise UnsupportedLayout('GC native header outside unit')
            locations.append(UnitLocation(pos, size, native))
        if end == len(blob):
            break
        tag, pos = end - 16, end
    if not locations:
        raise UnsupportedLayout('GC container has no kind-4 units; native80 geometry profile not established')
    return GcNative80World(blob, chunks, locations)
