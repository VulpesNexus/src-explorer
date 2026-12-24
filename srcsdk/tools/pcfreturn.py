"""Return fixed-topology Burnout 1 body edits from a source-stamped bundle.

PS2 (route b1-ps2-fixed-positions-1): body/LOD positions. GameCube (route
b1-gc-fixed-position-uv-1): body/LOD positions and any mesh's UVs. Both go
through the one `pcfwrite.Plan`; only the native encoder differs.
"""
import hashlib
import json
import os

from ..codecs import pcf, pcfwrite
from ..core import atomicwrite, openable
from ..model import bundle as bundle_mod

RECORD = 'vehicle_geometry.json'
ROUTE = 'b1-ps2-fixed-positions-1'
GC_ROUTE = 'b1-gc-fixed-position-uv-1'
ROUTES = {'ps2': ROUTE, 'gc': GC_ROUTE}
EXTENSIONS = pcf.PcfCodec.ext


class PcfReturnError(ValueError):
    pass


class NoRecord(PcfReturnError):
    pass


def writable(path, blob=None):
    if os.path.splitext(path)[1].lower() not in EXTENSIONS:
        return False, 'This is not a Burnout 1 PC*/AC* car file.'
    try:
        car = pcf.PcfCodec().parse(blob if blob is not None else openable.read_bytes(path))
        return pcfwrite.writable(car)
    except (ValueError, OSError) as exc:
        return False, str(exc)


def platform_of(path, blob=None):
    try:
        return pcf.PcfCodec().parse(blob if blob is not None else openable.read_bytes(path)).platform
    except (ValueError, OSError):
        return None


def plan(bundle, source):
    doc = bundle_mod.read(bundle)
    blob = openable.read_bytes(source)
    digest = hashlib.sha256(blob).hexdigest()
    ref = doc.get('source_ref') or {}
    if ref.get('sha256') != digest or ref.get('bytes') != len(blob):
        raise PcfReturnError('The chosen car is not the exact source this bundle was made from.')
    car = pcf.PcfCodec().parse(blob)
    result = pcfwrite.Plan(car)
    record_path = os.path.join(bundle, RECORD)
    if not os.path.isfile(record_path):
        raise NoRecord('No reshaped Burnout 1 mesh is recorded in this bundle.')
    try:
        with open(record_path, encoding='utf8') as fh:
            record = json.load(fh)
    except (ValueError, UnicodeError) as exc:
        raise PcfReturnError('The Burnout 1 edit record is not valid JSON.') from exc
    if not isinstance(record, dict) or not isinstance(record.get('meshes'), list):
        raise PcfReturnError('The Burnout 1 edit record must contain a mesh array.')
    if record.get('route') != ROUTES.get(car.platform) or record.get('sha256') != digest:
        raise PcfReturnError('This is not a Burnout 1 %s edit record for the source car.'
                             % ('GameCube' if car.platform == 'gc' else 'PS2'))
    claims = set()
    try:
        for row in record.get('meshes') or ():
            identity = (str(row['group']), int(row['atomic']), int(row['mesh']))
            if identity in claims:
                raise PcfReturnError('A source mesh is claimed twice in the edit record.')
            claims.add(identity)
            if car.platform == 'gc':
                result.set_corners(identity, row.get('corners'), row.get('uvs'))
            else:
                result.set_corners(identity, row['corners'])
    except (KeyError, TypeError, ValueError) as exc:
        raise PcfReturnError(str(exc)) from exc
    return result


def build(bundle, source, outdir):
    target = os.path.join(outdir, os.path.basename(source))
    why = atomicwrite.destination_refusal(source, target)
    if why:
        raise PcfReturnError(why)
    if os.path.exists(target):
        raise PcfReturnError('The output already exists; choose a new folder.')
    planned = plan(bundle, source)
    out, report = planned.apply()
    os.makedirs(outdir, exist_ok=True)
    atomicwrite.write_bytes(target, out)
    with open(target, 'rb') as fh:
        stored = fh.read()
    if stored != out:
        raise PcfReturnError('The written file did not read back exactly.')
    return {'wrote': target, 'bytes': len(out), 'identical': out == planned.car.blob,
            'applied': ['%s/%d/mesh%d' % key for key in planned.changed],
            'checked': len(planned.requests), 'target_sha256': hashlib.sha256(stored).hexdigest(),
            'readback': report}


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('bundle'); ap.add_argument('source'); ap.add_argument('--out', required=True)
    args = ap.parse_args(argv)
    try:
        print(json.dumps(build(args.bundle, args.source, args.out), indent=2))
    except (PcfReturnError, pcfwrite.NotWritable, OSError) as exc:
        print(str(exc)); return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
