"""Return bounded native Xbox vehicle position/UV edits from a source-stamped bundle."""
import hashlib
import json
import os

from ..codecs import bgv, bgvxboxwrite
from ..core import atomicwrite, openable
from ..model import bundle as bundle_mod

RECORD = 'vehicle_geometry.json'
ROUTE = 'xbox-indexed24-fixed-position-uv-1'
EXTENSIONS = ('.bgv', '.btv')


class XboxReturnError(ValueError):
    pass


class NoRecord(XboxReturnError):
    pass


def writable(path, blob=None):
    if os.path.splitext(path)[1].lower() not in EXTENSIONS:
        return False, 'This is not an Xbox BGV vehicle file.'
    try:
        car = bgv.VehicleContainerCodec().parse(blob if blob is not None else openable.read_bytes(path))
        return bgvxboxwrite.writable(bgv.VehicleContainerCodec().model_of(car))
    except (ValueError, OSError) as exc:
        return False, str(exc)


def plan(bundle, source):
    doc = bundle_mod.read(bundle)
    refusal = (doc.get('unavailable') or {}).get('vehicle-geometry-writeback')
    if refusal:
        raise XboxReturnError(str(refusal))
    blob = openable.read_bytes(source)
    digest = hashlib.sha256(blob).hexdigest()
    ref = doc.get('source_ref') or {}
    if ref.get('sha256') != digest or ref.get('bytes') != len(blob):
        raise XboxReturnError('The chosen car is not the exact source this bundle was made from.')
    car = bgv.VehicleContainerCodec().parse(blob)
    result = bgvxboxwrite.Plan(bgv.VehicleContainerCodec().model_of(car))
    record_path = os.path.join(bundle, RECORD)
    if not os.path.isfile(record_path):
        raise NoRecord('No reshaped Xbox vehicle mesh is recorded in this bundle.')
    with open(record_path, encoding='utf8') as fh:
        record = json.load(fh)
    if record.get('route') != ROUTE or record.get('sha256') != digest:
        raise XboxReturnError('This is not an Xbox vehicle position record for the source car.')
    claims = set()
    try:
        for row in record.get('meshes') or ():
            identity = (int(row['lod']), str(row['role']), int(row['slot']), int(row['mesh']))
            if identity in claims:
                raise XboxReturnError('A source mesh is claimed twice in the edit record.')
            claims.add(identity)
            result.set_corners(identity, row['corners'], row.get('uvs'))
    except (KeyError, TypeError, ValueError) as exc:
        raise XboxReturnError(str(exc)) from exc
    result.apply()  # Validate alias consistency before presenting the plan.
    return result


def _sound_banks(source):
    """The exact two case-preserved bank paths beside an existing Xbox car."""
    folder = os.path.dirname(source)
    stem = os.path.splitext(os.path.basename(source))[0]
    found = {}
    for name in os.listdir(folder):
        for suffix in ('.hwd', '.lwd'):
            if name.casefold() == (stem + suffix).casefold():
                found[suffix] = os.path.join(folder, name)
    if len(found) != 2:
        raise XboxReturnError('This Xbox car needs both .hwd and .lwd banks beside its BGV.')
    return found


def plan_waves(bundle, source, waves):
    """Plan PCM16 replacements from a source-stamped native bundle.

    Readback verifies every bank record's name, rate, length and data offset,
    all unchanged samples, and the replacement samples. No Xbox loop field
    is invented; vehiclesound refuses a stated loop.
    """
    from ..codecs import rwaudiobank
    from ..model import vehiclesound

    if os.path.splitext(source)[1].lower() != '.bgv':
        raise XboxReturnError('Engine banks belong to an existing Xbox BGV car.')
    if not isinstance(waves, dict) or not waves:
        raise XboxReturnError('Name at least one wave and a 16-bit mono WAV.')
    blob = openable.read_bytes(source)
    ref = (bundle_mod.read(bundle).get('source_ref') or {})
    if ref.get('sha256') != hashlib.sha256(blob).hexdigest() or ref.get('bytes') != len(blob):
        raise XboxReturnError('The chosen car is not the exact source this bundle was made from.')
    paths = _sound_banks(source)
    output = {}
    placed = set()
    for suffix, bank_path in paths.items():
        original = openable.read_bytes(bank_path)
        try:
            old = rwaudiobank.read(original)
            if not old.is_pcm:
                raise XboxReturnError('%s is not an Xbox PCM16 bank.' % bank_path)
            edited = original
            replacements = {}
            for name, wav in waves.items():
                if old.find(name) is None:
                    continue
                plan = vehiclesound.plan_replacement(edited, name, wav)
                edited = vehiclesound.apply(plan)
                replacements[name] = plan.encoded
                placed.add(name)
            new = rwaudiobank.read(edited)
            if len(new.blob) != len(old.blob) or new.header != old.header or new.payload != old.payload:
                raise XboxReturnError('%s changed its bank envelope.' % suffix)
            if len(new.waves) != len(old.waves):
                raise XboxReturnError('%s changed its wave count.' % suffix)
            for a, b in zip(old.waves, new.waves):
                expected = replacements.get(a.name, old.samples_of(a))
                if (a.name != b.name or a.rate != b.rate or a.bits != b.bits or
                        a.channels != b.channels or b.length != len(expected) or
                        new.samples_of(b) != expected):
                    raise XboxReturnError('%s wave %s differs on readback.' % (suffix, a.name))
                if b.data_offset < new.header or b.data_offset + b.length > len(edited):
                    raise XboxReturnError('%s wave %s has an invalid sample reference.' % (suffix, a.name))
        except (vehiclesound.SoundRefused, rwaudiobank.BankWaveError) as exc:
            raise XboxReturnError('%s: %s' % (suffix, exc)) from exc
        output[bank_path] = (edited, tuple(sorted(replacements)))
    missing = sorted(set(waves) - placed)
    if missing:
        raise XboxReturnError('Neither bank holds wave(s): %s.' % ', '.join(missing))
    return output


def build(bundle, source, outdir, waves=None):
    target = os.path.join(outdir, os.path.basename(source))
    why = atomicwrite.destination_refusal(source, target)
    if why:
        raise XboxReturnError(why)
    sound = plan_waves(bundle, source, waves) if waves else {}
    record = os.path.join(bundle, RECORD)
    planned = plan(bundle, source) if os.path.isfile(record) or not waves else None
    if planned is None:
        out, report = openable.read_bytes(source), {'changed_bytes': 0}
        applied, checked = [], 0
    else:
        out, report = planned.apply()
        applied = ['lod%d/%s%d/mesh%d' % key for key in planned.changed]
        checked = len(planned.requests)
    writes = {target: out}
    for bank_path, (blob, names) in sound.items():
        writes[os.path.join(outdir, os.path.basename(bank_path))] = blob
    for dest in writes:
        if os.path.exists(dest):
            raise XboxReturnError('The output already exists: %s.' % dest)
    os.makedirs(outdir, exist_ok=True)
    created = []
    try:
        for dest, blob in writes.items():
            atomicwrite.write_bytes(dest, blob)
            created.append(dest)
            if openable.read_bytes(dest) != blob:
                raise XboxReturnError('The written file did not read back exactly: %s.' % dest)
    except Exception:
        for dest in created:
            os.unlink(dest)
        raise
    return {'wrote': target, 'banks_written': [p for p in writes if p != target],
            'bytes': len(out), 'identical': out == openable.read_bytes(source),
            'applied': applied, 'checked': checked,
            'target_sha256': hashlib.sha256(out).hexdigest(), 'readback': report,
            'sound_waves': {os.path.basename(p): list(names)
                            for p, (_blob, names) in sound.items() if names}}


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('bundle'); ap.add_argument('source'); ap.add_argument('--out', required=True)
    ap.add_argument('--wave', action='append', default=[], metavar='NAME=WAV',
                    help='replace this named PCM16 wave in each matching bank')
    args = ap.parse_args(argv)
    try:
        waves = {}
        for item in args.wave:
            if '=' not in item or not item.split('=', 1)[0]:
                raise XboxReturnError('--wave needs NAME=WAV')
            name, wav = item.split('=', 1)
            if name in waves:
                raise XboxReturnError('A wave was named twice: %s' % name)
            waves[name] = wav
        print(json.dumps(build(args.bundle, args.source, args.out, waves), indent=2))
    except (XboxReturnError, bgvxboxwrite.NotWritable, OSError) as exc:
        print(str(exc)); return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
