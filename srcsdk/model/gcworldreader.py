"""Private standalone, read-only B1 GC native80 geometry API.

Input is bytes plus an explicit measured interpretation and unit location.
No filesystem I/O, SDK codec registration, texture resolution, or writing.
Choosing a profile declares interpretation; it does not authenticate a build.
"""
from dataclasses import dataclass
import hashlib
import struct
from .gcworldnative80 import decode, map_geometry

@dataclass(frozen=True)
class MeasuredProfile:
    id: str
    title: str
    platform: str
    byte_order: str
    native_record_bytes: int
    consumer_executable_sha256: str
    measured_payload_sha256: str

B1_GC_NATIVE80 = MeasuredProfile(
    'b1-gc-20020306-native80-vat0', 'Burnout 1', 'gamecube', 'big', 80,
    'e603ed0448b67b5898ed6a12d6c3fa4719eba4ebea44cfccfc9d081186f5f604',
    '06b0cfd24178bd5109682af3c652d0e713cdbbd32dfe0194c56fa0604e1e1769')

class UnsupportedLayout(ValueError):
    """The explicit interpretation or bytes fail a bounded reader contract."""

@dataclass
class GeometryRead:
    scene: object
    geometry: dict
    provenance: dict
    unit_bytes: bytes
    tag_bytes: bytes

def read_unit(blob, *, profile, unit_offset, unit_size, native_offset,
              texture_references=None):
    """Decode one unit without applying dynamic view or selecting a texture.

    texture_references, if supplied, are caller-owned evidence rows using the
    proven pointer/record identities. They are copied, never selected or
    promoted to resident bindings. None means unexamined, not no candidates.
    Unsupported GX forms are rejected, not retried under another profile.
    Returned unit/tag bytes preserve unknown fields; no writer is provided.
    """
    if not isinstance(profile, MeasuredProfile) or profile != B1_GC_NATIVE80:
        raise UnsupportedLayout('Unsupported explicit measured profile')
    if not isinstance(blob, (bytes, bytearray, memoryview)):
        raise TypeError('blob must be bytes-like')
    blob = bytes(blob)  # Snapshot a mutable caller buffer before interpreting.
    if any(type(v) is not int for v in (unit_offset, unit_size, native_offset)):
        raise TypeError('unit location values must be integers, not booleans')
    if len(blob) < 4 or int.from_bytes(blob[:4], 'big') not in (0xAF20000B, 0xAF22000B):
        raise UnsupportedLayout('Not a measured B1 GC world header')
    if not (16 <= unit_offset <= len(blob)-96 and 96 <= unit_size <= len(blob)-unit_offset
            and unit_offset <= native_offset <= unit_offset+unit_size-96):
        raise UnsupportedLayout('Unit/native bounds outside supplied bytes')
    try:
        geometry = decode(blob, unit_offset, unit_size, native_offset)
    except (ValueError, struct.error, IndexError) as exc:
        raise UnsupportedLayout('native80 validation: ' + str(exc)) from exc
    digest = hashlib.sha256(blob).hexdigest()
    if texture_references is None:
        texture_references = [
            {'record': r['record'], 'pointer': r['material_pointer'],
             'null_skips_draw': r['material_pointer'] == 0, 'candidates': [],
             'candidate_status': 'not examined by geometry reader',
             'unique_header_hashes': 0, 'unique_chunk_hashes': 0}
            for r in geometry['records']]
        texture_evidence = 'not examined'
    else:
        if not isinstance(texture_references, (list, tuple)) or any(
                not isinstance(r, dict) or not {'record', 'pointer', 'null_skips_draw', 'candidates'} <= r.keys()
                for r in texture_references):
            raise ValueError('Invalid caller texture-reference schema')
        texture_evidence = 'caller-supplied candidates; reader does not authenticate residency or payload'
    raw_native = blob[native_offset:native_offset+64]
    try:
        scene, provenance = map_geometry(geometry, raw_native, texture_references, digest)
    except ValueError as exc:
        raise UnsupportedLayout('scene mapping validation: ' + str(exc)) from exc
    scene.name = 'B1 GC native80 unit; geometry-only, incomplete color/material interpretation'
    provenance.update(
        declared_profile=profile.__dict__.copy(),
        content_matches_measured_payload=(digest == profile.measured_payload_sha256),
        build_detection='not performed; profile is explicit caller input',
        texture_evidence=texture_evidence,
        source_byte_count=len(blob),
        unit_sha256=hashlib.sha256(blob[unit_offset:unit_offset+unit_size]).hexdigest(),
        native_header_hex=blob[native_offset:native_offset+96].hex(),
        unit_prefix_hex=blob[unit_offset:unit_offset+64].hex(),
        header_count_candidate=geometry['header_count_candidate'],
        header_count_status=geometry['header_count_status'],
        unresolved_fields=['header-count producer semantics', 'opaque native/record words',
                           'texture residency and pixels', 'sampler/alpha/material state',
                           'color encoding/export normalization', 'PVS/visibility',
                           'dynamic camera/projection/culling', 'writer/runtime acceptance'])
    for row in provenance['records']:
        at = row['record']['record_offset']
        row['raw_record_hex'] = blob[at:at+80].hex()
    return GeometryRead(scene, geometry, provenance,
                        blob[unit_offset:unit_offset+unit_size], blob[unit_offset-16:unit_offset])
