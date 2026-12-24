"""Generate, check, and compare SRC's registered Progress Atlas."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from srcsdk.knowledge import progressatlas as atlas, progressview
from srcsdk.tools import generated

OUTPUT = atlas.SOFTWARE/'srcsdk/progress'
#: Immutable milestone snapshots, oldest first: (baseline file stem, label, delta file).
#: Each delta compares a milestone with the next one; the last compares with HEAD.
MILESTONES = (
    ('pre-frontier-closure', 'Frontier closure sprint', 'PROGRESS_DELTA_FRONTIER_SPRINT.md', 'frontier sprint'),
    ('pre-frontier-expansion', 'Frontier expansion sprint', 'PROGRESS_DELTA_FRONTIER_EXPANSION.md', 'frontier expansion sprint'),
)
BASELINE = OUTPUT/('baselines/'+MILESTONES[-1][0]+'.json')
HEADLINE = ('vehicle_geometry_contexts', 'native_edit_contexts', 'runtime_certified_contexts',
            'population_zero_edit_certificates', 'vehicle_known_domain_cells', 'open_first_bad_boundaries')

def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))

def render(output=None, baseline=None, inputs=None):
    output = Path(output or OUTPUT)
    data = atlas.build(inputs if inputs is not None else atlas.acquire())
    head = atlas.snapshot(data)
    snaps = [read_json(OUTPUT/('baselines/'+m[0]+'.json')) for m in MILESTONES]
    if baseline: snaps[-1] = read_json(baseline)
    pages, history = {}, []
    for n, (stem, label, delta_file, title) in enumerate(MILESTONES):
        after = snaps[n+1] if n+1 < len(snaps) else head
        delta = atlas.compare(snaps[n], after)
        pages[delta_file] = atlas.delta_markdown(delta, title)
        history.append({'milestone': stem, 'label': label, 'as_of': snaps[n]['as_of'],
                        'source_digest': snaps[n]['source_digest'], 'delta_file': delta_file,
                        'until': 'HEAD' if n+1 == len(snaps) else MILESTONES[n+1][0],
                        'metrics_before': {k: snaps[n]['metrics'].get(k) for k in HEADLINE},
                        'metrics_after': {k: after['metrics'].get(k) for k in HEADLINE},
                        'counts': {k: len(v) for k, v in delta.items() if isinstance(v, list)}})
    pages.update(progressview.render(data, delta, history))
    pages['snapshots/current.json'] = atlas.canonical_json(head)
    return {str(output/key):value for key,value in pages.items()}

def require_fresh(output=None, baseline=None):
    stale = generated.check(render(output, baseline))
    if stale:
        raise atlas.AtlasError('Progress Atlas freshness gate: '+
                               '; '.join(generated.describe(s) for s in stale))

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--write', action='store_true')
    modes.add_argument('--check', action='store_true')
    modes.add_argument('--compare', nargs=2, metavar=('BASE','HEAD'))
    parser.add_argument('--output', type=Path)
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--inputs', type=Path, help='replay frozen source acquisition JSON')
    parser.add_argument('--json', type=Path, dest='json_out')
    parser.add_argument('--markdown', type=Path)
    parser.add_argument('--snapshot', type=Path, help='write a compact milestone snapshot with --write')
    args = parser.parse_args(argv)
    try:
        if args.compare:
            delta = atlas.compare(*(read_json(p) for p in args.compare))
            text = atlas.delta_markdown(delta)
            if args.json_out: generated.write({str(args.json_out):atlas.canonical_json(delta)})
            if args.markdown: generated.write({str(args.markdown):text})
            print(text, end='')
            return 0
        inputs = read_json(args.inputs) if args.inputs else None
        pages = render(args.output, args.baseline, inputs)
        if args.check:
            stale = generated.check(pages)
            for item in stale: print(generated.describe(item))
            if not stale: print('FRESH Progress Atlas: '+str(len(pages))+' artifacts')
            return 1 if stale else 0
        for item in generated.write(pages): print('wrote '+item)
        if args.snapshot:
            current = next(v for k,v in pages.items() if k.endswith('snapshots/current.json'))
            generated.write({str(args.snapshot):current})
        return 0
    except (atlas.AtlasError, ValueError, OSError) as exc:
        print('REFUSED Progress Atlas: '+str(exc))
        return 2

if __name__ == '__main__':
    raise SystemExit(main())
