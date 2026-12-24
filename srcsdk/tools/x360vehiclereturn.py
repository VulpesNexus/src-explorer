"""Return bounded native Xbox360 vehicle position/UV0 edits from a source-stamped bundle.

Bundles stamped `x360-fixed-position-uv0-1` return fixed-size positions (inside each
object's original vertex box and origin distance) and UV0; older `x360-fixed-uv0-1`
bundles keep their UV-only contract and refuse any position change.
"""
import hashlib
import json
import os

from ..codecs import bgv, bgvx360write
from ..core import atomicwrite, openable
from ..model import bundle as bundle_mod

RECORD = 'vehicle_geometry.json'
ROUTE = 'x360-fixed-uv0-1'
POSITION_ROUTE = 'x360-fixed-position-uv0-1'
ROUTES = (ROUTE, POSITION_ROUTE)
EXTENSIONS = ('.bgv', '.btv')


class X360ReturnError(ValueError):
    pass


class NoRecord(X360ReturnError):
    pass


def writable(path, blob=None):
    if os.path.splitext(path)[1].lower() not in EXTENSIONS:
        return False, 'This is not an Xbox BGV vehicle file.'
    try:
        car = bgv.VehicleContainerCodec().parse(blob if blob is not None else openable.read_bytes(path))
        return bgvx360write.writable(car)
    except (ValueError, OSError) as exc:
        return False, str(exc)


def plan(bundle, source):
    doc = bundle_mod.read(bundle)
    route = doc.get('geometry_return')
    if route not in ROUTES:
        raise X360ReturnError('This is not a source-bound Xbox360 native edit bundle.')
    refusal = (doc.get('unavailable') or {}).get('vehicle-geometry-writeback')
    if refusal:
        raise X360ReturnError(str(refusal))
    blob = openable.read_bytes(source)
    digest = hashlib.sha256(blob).hexdigest()
    ref = doc.get('source_ref') or {}
    if ref.get('sha256') != digest or ref.get('bytes') != len(blob):
        raise X360ReturnError('The chosen car is not the exact source this bundle was made from.')
    car = bgv.VehicleContainerCodec().parse(blob)
    result = bgvx360write.Plan(car, positions=route == POSITION_ROUTE)
    record_path = os.path.join(bundle, RECORD)
    if not os.path.isfile(record_path):
        raise NoRecord('No reshaped Xbox vehicle mesh is recorded in this bundle.')
    with open(record_path, encoding='utf8') as fh:
        record = json.load(fh)
    if record.get('route') != route or record.get('sha256') != digest:
        raise X360ReturnError('This is not an Xbox360 vehicle edit record for this bundle and source car.')
    claims = set()
    try:
        for row in record.get('meshes') or ():
            identity = (int(row['lod']), str(row['role']), int(row['slot']), int(row['mesh']))
            if identity in claims:
                raise X360ReturnError('A source mesh is claimed twice in the edit record.')
            claims.add(identity)
            result.set_corners(identity, row.get('corners'), row.get('uvs'))
    except (KeyError, TypeError, ValueError) as exc:
        raise X360ReturnError(str(exc)) from exc
    result.apply()  # Validate alias consistency before presenting the plan.
    return result


def build(bundle, source, outdir):
    target = os.path.join(outdir, os.path.basename(source))
    why = atomicwrite.destination_refusal(source, target)
    if why:
        raise X360ReturnError(why)
    if os.path.exists(target):
        raise X360ReturnError('The output already exists; choose a new folder.')
    planned = plan(bundle, source)
    out, report = planned.apply()
    os.makedirs(outdir, exist_ok=True)
    atomicwrite.write_bytes(target, out)
    with open(target, 'rb') as fh:
        stored = fh.read()
    if stored != out:
        raise X360ReturnError('The written file did not read back exactly.')
    return {'wrote': target, 'bytes': len(out), 'identical': out == planned.source,
            'applied': ['lod%d/%s%d/mesh%d' % key for key in planned.changed],
            'checked': len(planned.requests), 'target_sha256': hashlib.sha256(stored).hexdigest(),
            'readback': report}


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('bundle'); ap.add_argument('source'); ap.add_argument('--out', required=True)
    args = ap.parse_args(argv)
    try:
        print(json.dumps(build(args.bundle, args.source, args.out), indent=2))
    except (X360ReturnError, bgvx360write.NotWritable, OSError) as exc:
        print(str(exc)); return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
