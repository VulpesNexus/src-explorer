"""Measured-model policy; shared by readers, UI, and future bundle guards."""
from ..model.gcworldmodel import GcNative80World, UnsupportedMetadata
from ..core.capability import Availability as A

WRITER_SCOPE = ('Writer proof covers the previously supported PSW layouts (1,054 parsed files); '
                'the newly readable GC native80 geometry variant is read-only and excluded from that proof.')
WRITE_REFUSAL = ('GC native80 is read-only: native writing, editing, replacement, and returnable '
                 'bundles are unproven. A partial geometry projection is not an authoring model.')
GEOMETRY_LIMIT = ('Partial native80 mesh projection only: RGB rendering, texture residency/materials, '
                  'PVS, collision, stream hulls, and complete world semantics are not established.')
METADATA_REFUSAL = ('GC full-world metadata is unknown: material/resident joins, texture residency, '
                    'PVS, collision, and stream hulls are not decoded by the geometry reader.')
ALLOWED_READS = frozenset(('geometry', 'outline', 'validation'))
#: What `tools.trackexport` asks for on its way to a one-way bundle. A world
#: that states `read_only_reason` is read in full, so these are not refused;
#: every return route names another operation and still is.
EXPORT_READS = frozenset(('trackexport parsed world', 'track logical bundle', 'bundle-export',
                          '_instance_rows', '_corona_rows', '_generation_of'))


def is_geometry_world(world):
    return isinstance(world, GcNative80World)


def authoring_refusal(world, operation='build'):
    if is_geometry_world(world):
        return WRITE_REFUSAL
    if operation in EXPORT_READS:
        return ''
    return getattr(world, 'read_only_reason', '') or ''


def operation_refusal(world, operation):
    if not is_geometry_world(world) or operation in ALLOWED_READS:
        return ''
    return '%s refused: %s' % (operation, METADATA_REFUSAL)


def capability_overrides(world, report=None, previews=None):
    if not is_geometry_world(world):
        return {}
    from ..core import preview
    scene = (previews or {}).get(preview.SCENE)
    measured = dict(source_sha256=world.sha256,
                    content_matches_measured_payload=world.content_matches_measured_payload,
                    selected_profile=world.profile.id,
                    native_layout_status=world.native_layout_status)
    rows = {
        'parse': A.partial('Container locations decoded; '+GEOMETRY_LIMIT, **measured),
        'structure': A.partial('Only measured chain tags and native-unit locations are structured; '+METADATA_REFUSAL),
        'byte-accounting': A.absent('Semantic ownership ledger is not integrated; no rebuild follows from retained raw bytes.'),
        'images': A.unknown('Texture pixels/residency are not decoded; absence of images is not established.'),
        'evidence': A.partial('Geometry evidence is scoped to the selected native80 profile and held payload; PS2 world claims do not apply.', **measured),
        'rebuild': A.absent(WRITE_REFUSAL, capability='R', attempted=False),
    }
    rows['validate'] = (A.partial('Checked chain/native geometry invariants only; '+GEOMETRY_LIMIT,
                                  errors=report.counts()['ERROR'], **measured)
                        if report is not None else A.unknown('Native geometry validation has not completed.'))
    rows['geometry'] = (A.partial(GEOMETRY_LIMIT, meshes=len(scene.meshes),
                                  placements=len(scene.placements()), vertices=scene.vertex_count(),
                                  triangles=scene.triangle_count())
                        if scene is not None and scene.meshes else
                        A.absent('No completed geometry projection is available; '+GEOMETRY_LIMIT))
    return rows
