"""The Atlas landing page as data: areas, pipelines, frontier order, and delta classes.

Everything here is a selector over the compiled Atlas (`progressatlas.build`) and
the asset-kind maturity join (`model.maturity`), never a second dataset. The page,
the README SVG, and the tests read this one block, so a capability that moves in a
source owner moves every summary cell, frontier card, and headline count at once.

Rules this module keeps (PROGRESS_COUNTING_RULES.md):

* Every cell carries its own components, each with a named numerator, denominator,
  unit, and source. Components from different populations are shown side by side
  and only their *states* combine; their numbers are never added.
* NOT MEASURED is not zero. A stage with no population is `unmeasured` (?), not
  `none` (\u25cb).
* Knowledge and capability stay separate columns. An area can be understood and
  not writable; the map says so instead of colouring it as failed.
* The frontier order is a declared sort (effort class, then contexts unlocked),
  not a priority score.
"""
from __future__ import annotations
import collections
import re

#: Summary pipeline. Each stage belongs to one band; the bands are what the
#: landing page uses to separate "understood" from "usable" from "proven".
PIPELINE = (
    ('decode', 'Decode', 'research', 'The bytes parse: a decoder or structured layout exists'),
    ('understand', 'Meaning', 'research', 'Understand: fields carry named meaning (semantic objects or domain cells)'),
    ('view', 'View', 'tooling', 'SRC Explorer shows the content, not only its structure'),
    ('export', 'Export', 'tooling', 'A projection reaches Blender or an export format'),
    ('rebuild', 'Rebuild', 'tooling', 'An unedited file re-encodes byte-exactly'),
    ('edit', 'Edit', 'tooling', 'A bounded native edit returns into the original format'),
    ('author', 'Author', 'tooling', 'Structural authoring and an installable package'),
    ('runtime', 'Runtime', 'proof', 'The game cold-boots an edited asset and uses it'),
)
STAGE_KEYS = tuple(s[0] for s in PIPELINE)
#: Plain-language statement of what is missing when a frontier sits at a stage.
MISSING = {'decode': 'some bytes are not decoded yet', 'understand': 'some fields have no known meaning yet',
           'view': 'not fully displayable yet (appearance or placement)', 'export': 'cannot be exported yet',
           'rebuild': 'cannot be rebuilt byte-exactly yet', 'edit': 'edits cannot be written back yet',
           'author': 'structure (new geometry, parts, materials) cannot be authored yet',
           'runtime': 'works offline; not yet booted in the game with an edit'}
BANDS = (('research', 'Research'), ('tooling', 'Tooling'), ('proof', 'Proof'))

#: Cell states and their glyphs. Glyph and fill both encode state, so the map
#: never depends on colour alone.
STATES = collections.OrderedDict([
    ('complete', ('\u2713', 'Complete for every unit in the population')),
    ('partial', ('\u25d0', 'Some of the population')),
    ('none', ('\u25cb', 'Measured population; none yet')),
    ('unmeasured', ('?', 'No population measures this stage')),
])
FRONTIER_GLYPH = '\u2192'
BLOCKER_GLYPH = '\u26d4'
#: Blocker types that are genuine blockers (no route held), not work to do.
BLOCKING = ('EXTERNAL_BLOCKER', 'NO_RUNTIME_ROUTE')

#: Areas of the landing map. Each registry family and each asset kind belongs to
#: exactly one area; `summarize` refuses a family or kind that maps nowhere, so a
#: new discovery cannot silently vanish from the front page.
AREAS = (
    ('vehicles', 'Vehicles', ('vehicle', 'model'), ('vehicle',)),
    ('tracks', 'Tracks & worlds', ('track', 'crash-junction'), ('world',)),
    ('ai', 'AI & racing lines', (), ('track-logic',)),
    ('cameras', 'Cameras & replay', ('replay-cameras',), ()),
    ('traffic', 'Traffic', ('traffic-library',), ('traffic',)),
    ('collision', 'Collision & physics', (), ('collision',)),
    ('textures', 'Textures & images', ('texture-dictionary',), ('texture',)),
    ('audio', 'Audio & music', ('wave-bank', 'sound-model'), ('audio',)),
    ('gameplay', 'Gameplay data', (), ('parameters',)),
    ('frontend', 'Frontend & UI', ('frontend',), ('frontend',)),
    ('saves', 'Progression & saves', ('save-game',), ()),
    ('video', 'Video', ('video',), ('video',)),
    ('executables', 'Executables & debug', ('executable',), ('executable', 'authoring')),
    ('disc', 'Disc & packaging', ('disc',), ('container',)),
    ('other', 'Other ports & foreign', (), ('foreign', 'ds-port', 'unclassified')),
)
#: Asset-kind maturity dimension feeding each pipeline stage.
MATURITY_STAGE = {'decode': 'reverse-engineering', 'understand': 'understanding',
                  'view': 'explorer', 'export': 'blender', 'rebuild': 'round-trip',
                  'edit': 'editing'}
#: What a maturity score counts, per dimension (model.maturity bases).
MATURITY_UNIT = {'reverse-engineering': 'root extensions decoded',
                 'understanding': 'semantic objects modelled',
                 'explorer': 'codecs render content',
                 'blender': 'Blender projections',
                 'round-trip': 'codecs round-trip proven',
                 'editing': 'semantic objects writable'}
TITLES = ('Burnout', 'Burnout 2', 'Burnout 3', 'Burnout Legends', 'Burnout Revenge',
          'Burnout Dominator')
PLATFORMS = ('PS2', 'Xbox', 'GameCube', 'PSP', 'Xbox 360')
#: Declared frontier sort: work whose code exists comes before an adapter, an
#: adapter before a structural gap, a structural gap before deep semantics.
EFFORT_ORDER = {'runtime': 0, 'bounded': 1, 'large': 2, 'deep': 3}
POSITIVE = {'PROVEN', 'CONTRACT_PROVEN', 'REGISTERED', 'SCOPED_PROOF', 'CERTIFIED'}
#: Headline measures the delta panel names, in display order.
DELTA_METRICS = ('vehicle_geometry_contexts', 'native_edit_contexts',
                 'runtime_certified_contexts', 'population_zero_edit_certificates',
                 'b2_unclassified_vehicle_objects', 'vehicle_known_domain_cells',
                 'registered_codec_writers', 'open_first_bad_boundaries')
#: For these measures a lower value is progress.
LOWER_IS_BETTER = ('b2_unclassified_vehicle_objects', 'open_first_bad_boundaries')

_BUILD = re.compile(r'^(?P<title>Burnout(?: [0-9]| 3| Legends| Revenge| Dominator)?)\b.*\((?P<platform>PS2|Xbox|GameCube|PSP|Xbox 360|X360)\)\s*$')


class SummaryError(ValueError):
    pass


def component(n, d, unit, source):
    return {'value': n, 'denominator': d, 'unit': unit, 'source': source}


def cell_state(components):
    """Combine component states without adding their numbers."""
    measured = [c for c in components if c['denominator']]
    if not measured:
        return 'unmeasured'
    if all(c['value'] == c['denominator'] for c in measured):
        return 'complete'
    if all(c['value'] == 0 for c in measured):
        return 'none'
    return 'partial'


def _title_platform(folder):
    m = _BUILD.match(folder)
    if not m:
        return None
    title = {'Burnout 1': 'Burnout'}.get(m.group('title'), m.group('title'))
    platform = {'X360': 'Xbox 360'}.get(m.group('platform'), m.group('platform'))
    return title, platform


def receipt_contexts(rows):
    """Title/platform pairs a zero-edit population receipt actually covers,
    read from each row's build folder (the corpus shape is an invariant)."""
    out = set()
    for row in rows:
        path = str(row.get('path', '')).replace('\\', '/')
        tp = _title_platform(path.split('/', 1)[0])
        if tp:
            out.add(tp)
    return out


def _positive(unit, stage):
    return unit['capabilities'][stage]['state'] in POSITIVE


def vehicle_contexts(data, populations):
    """One row per held title/platform vehicle context, with the summary stage
    each has reached and the source of every stage verdict."""
    contexts = collections.OrderedDict()
    units = data['units']
    for u in units:
        if u['unit_kind'] != 'vehicle_context':
            continue
        key = (u['titles'][0], u['platforms'][0])
        row = contexts.setdefault(key, {'title': key[0], 'platform': key[1], 'profiles': [],
                                        'stages': {s: False for s in STAGE_KEYS},
                                        'sources': {s: [] for s in STAGE_KEYS}})
        row['profiles'].append(u['profile'])
        for stage, atlas_stage in (('decode', 'parse'), ('view', 'visualize'),
                                   ('export', 'export'), ('edit', 'fixed_edit')):
            if _positive(u, atlas_stage):
                row['stages'][stage] = True
                row['sources'][stage].append(u['id'])
        if _positive(u, 'runtime_verified'):
            row['stages']['runtime'] = True
            row['sources']['runtime'].extend('certificate/' + c for c in u['certificate_ids'])
        state = u['capabilities']['runtime_verified']['state']
        if state == 'PARTIAL_RUNTIME':
            row.setdefault('runtime_kind', set()).add('front-end cold boot only (race unobserved on emulator or console)')
        elif state == 'FAILED':
            row.setdefault('runtime_kind', set()).add('cold boot FAILED: edit not drawn')
        for w in u.get('recomp_runtime', []):
            if w['result'] == 'PASS':
                # Never a runtime stage: an independent recompilation is not the original game.
                row.setdefault('runtime_kind', set()).add('recompilation witness: %s drawn (RECOMP_RUNTIME, not console)'
                                                          % (w.get('scope') or 'run').replace('_', ' '))
    rebuilt = set()
    for name, rows in populations.items():
        for tp in receipt_contexts(rows):
            rebuilt.add(tp)
            if tp in contexts:
                contexts[tp]['sources']['rebuild'].append('population/' + name)
    for u in units:
        if u['unit_kind'] != 'product_contract' or u['asset_family'] != 'vehicle':
            continue
        for title in u['titles']:
            for platform in u['platforms']:
                row = contexts.get((title, platform))
                if not row:
                    continue
                for stage, atlas_stage in (('rebuild', 'zero_edit_rebuild'), ('edit', 'fixed_edit'),
                                           ('author', 'package_apply'), ('runtime', 'runtime_verified')):
                    if _positive(u, atlas_stage):
                        row['stages'][stage] = True
                        row['sources'][stage].append(u['id'])
                if _positive(u, 'runtime_verified'):
                    row.setdefault('runtime_kind', set()).add('historical journey')
    for key, row in contexts.items():
        if key in rebuilt:
            row['stages']['rebuild'] = True
        if row['stages']['edit']:
            # A native edit return re-encodes the file; that is a rebuild.
            row['stages']['rebuild'] = True
        row['profiles'].sort()
        kinds = set(row.pop('runtime_kind', set()))
        if row['stages']['runtime'] and any(s.startswith('certificate/') for s in row['sources']['runtime']):
            kinds.add('cold-boot certificate')
        row['runtime_kind'] = sorted(kinds)
        reached = [s for s in STAGE_KEYS if s != 'understand' and row['stages'][s]]
        row['highest'] = reached[-1] if reached else None
    return contexts


def _maturity_components(rows, kinds, dimension):
    out = []
    for row in rows:
        if row['kind'] not in kinds:
            continue
        score = row['dimensions'][dimension]
        if score['state'] == 'measured':
            out.append(component(score['value'], score['of'], MATURITY_UNIT[dimension],
                                 'model.maturity:' + row['kind'] + ' (' + score['basis'] + ')'))
    return out


def _frontiers(data):
    return [u for u in data['units'] if u['unit_kind'] == 'frontier']


def area_rows(data, maturity, contexts):
    units = data['units']
    families = {u['asset_family'] for u in units if u['unit_kind'] == 'format'}
    kinds = {r['kind'] for r in maturity}
    mapped_f = [f for a in AREAS for f in a[3]]
    mapped_k = [k for a in AREAS for k in a[2]]
    for name, mapped, present in (('family', mapped_f, families), ('asset kind', mapped_k, kinds)):
        dup = [x for x, n in collections.Counter(mapped).items() if n > 1]
        if dup:
            raise SummaryError(name + ' mapped to two areas: ' + ', '.join(dup))
        lost = sorted(present - set(mapped))
        if lost:
            raise SummaryError(name + ' has no landing area: ' + ', '.join(lost))
    frontiers = _frontiers(data)
    rows = []
    for ident, label, area_kinds, area_families in AREAS:
        formats = [u for u in units if u['unit_kind'] == 'format' and u['asset_family'] in area_families]
        contracts = [u for u in units if u['unit_kind'] == 'product_contract'
                     and ((ident == 'vehicles' and u['asset_family'] == 'vehicle')
                          or (ident == 'tracks' and u['asset_family'] == 'world'))]
        cells = collections.OrderedDict()
        if ident == 'vehicles':
            n = len(contexts)
            def ctx(stage, unit='title/platform contexts'):
                return component(sum(c['stages'][stage] for c in contexts.values()), n, unit,
                                 'vehicle contexts (representative gates, receipts, contracts)')
            cells_metric = data['metrics']['vehicle_known_domain_cells']
            known, domains = cells_metric['value'], cells_metric['denominator']
            for stage in STAGE_KEYS:
                cells[stage] = [component(known, domains, 'semantic domain cells known',
                                          'vehicle correlation matrix')] if stage == 'understand' else [ctx(stage)]
        else:
            for stage in STAGE_KEYS:
                comps = []
                if stage in MATURITY_STAGE:
                    comps = _maturity_components(maturity, area_kinds, MATURITY_STAGE[stage])
                if stage == 'decode' and formats:
                    comps.append(component(sum(u['knowledge']['state'] not in ('UNSEEN', 'IDENTIFIED') for u in formats),
                                           len(formats), 'registered formats structured', 'core.formatregistry'))
                if contracts and stage in ('edit', 'author', 'runtime'):
                    atlas_stage = {'edit': 'fixed_edit', 'author': 'package_apply', 'runtime': 'runtime_verified'}[stage]
                    measured = [u for u in contracts if u['capabilities'][atlas_stage]['state'] != 'NOT_MEASURED']
                    if measured:
                        comps.append(component(sum(_positive(u, atlas_stage) for u in measured), len(measured),
                                               'product capability contracts', 'core.productcap'))
                cells[stage] = comps
        area_frontiers = [f for f in frontiers if _area_of_family(f['asset_family']) == ident]
        open_rows = [f for f in area_frontiers if not f['frontier']['closed']]
        stage_cells = []
        for stage in STAGE_KEYS:
            here = [f['id'] for f in open_rows if f['frontier'].get('stage') == stage]
            blocked = [f['id'] for f in open_rows if f['frontier'].get('stage') == stage
                       and f['frontier'].get('blocker_type') in BLOCKING]
            stage_cells.append({'stage': stage, 'state': cell_state(cells[stage]),
                                'components': cells[stage], 'frontiers': here, 'blocked': blocked})
        research = [c for c in stage_cells if c['stage'] in ('decode', 'understand')]
        if ident == 'vehicles':
            basis = str(len(contexts)) + ' title/platform contexts'
        else:
            parts = []
            if area_kinds:
                parts.append(str(len(area_kinds)) + ' asset kind' + ('' if len(area_kinds) == 1 else 's'))
            if formats:
                parts.append(str(len(formats)) + ' format record' + ('' if len(formats) == 1 else 's'))
            basis = ', '.join(parts) or 'nothing registered'
        rows.append({'id': ident, 'label': label, 'basis': basis, 'asset_kinds': list(area_kinds),
                     'families': list(area_families), 'cells': stage_cells,
                     'research_state': _band_state(research),
                     'tooling_state': _band_state([c for c in stage_cells if c['stage'] in
                                                   ('view', 'export', 'rebuild', 'edit', 'author')]),
                     'proof_state': stage_cells[-1]['state'],
                     'open_frontiers': len(open_rows), 'closed_frontiers': len(area_frontiers) - len(open_rows),
                     'formats': len(formats)})
    return rows


def _area_of_family(family):
    for ident, _, _, families in AREAS:
        if family in families:
            return ident
    return None


def _band_state(cells):
    states = [c['state'] for c in cells if c['state'] != 'unmeasured']
    if not states:
        return 'unmeasured'
    if all(s == 'complete' for s in states):
        return 'complete'
    if all(s == 'none' for s in states):
        return 'none'
    return 'partial'


def frontier_order(data, contexts, metrics):
    """Open frontiers in the declared order, each with its generated unlock impact."""
    profile_ctx = {}
    for key, row in contexts.items():
        for p in row['profiles']:
            profile_ctx[p] = key
    rows = []
    for unit in _frontiers(data):
        f = unit['frontier']
        if f['closed']:
            continue
        stage = f.get('stage')
        if stage not in STAGE_KEYS:
            raise SummaryError('frontier lacks a pipeline stage: ' + unit['id'])
        profiles = f.get('profiles') or []
        if len(profiles) != f['breadth']:
            raise SummaryError('frontier breadth disagrees with its profiles: ' + unit['id'])
        unknown = [p for p in profiles if p not in profile_ctx]
        if unknown:
            raise SummaryError('frontier names unknown profiles: ' + unit['id'] + ' ' + ', '.join(unknown))
        targets = sorted({profile_ctx[p] for p in profiles})
        pending = [t for t in targets if not contexts[t]['stages'][stage]]
        moves = None
        # A gate that already passes for every named context while the row is
        # still declared open is declaration drift, shown rather than hidden.
        drift = stage in ('decode', 'edit', 'runtime') and bool(targets) and not pending
        metric = {'edit': 'native_edit_contexts', 'runtime': 'runtime_certified_contexts'}.get(stage)
        if metric and metric in metrics and pending:
            m = metrics[metric]
            moves = {'metric': metric, 'before': m['value'], 'after': m['value'] + len(pending),
                     'denominator': m['denominator']}
        rows.append({'id': unit['id'], 'label': f['title'] + ' / ' + f['platform'] + ' ' + f['domain'].replace('_', ' '),
                     'title': f['title'], 'platform': f['platform'], 'family': f['asset_family'],
                     'area': _area_of_family(f['asset_family']),
                     # A declared plain-language line replaces the stage's generic phrase where the
                     # generic one would mislead or fail to tell two frontiers apart.
                     'stage': stage, 'missing': f.get('plain') or MISSING[stage], 'effort': f['effort'], 'blocker_type': f['blocker_type'],
                     'blocked': f['blocker_type'] in BLOCKING,
                     'passed': list(f['passed_stages']), 'last_passing_stage': f['last_passing_stage'],
                     'first_bad_boundary': f['first_bad_boundary'], 'reason': f['blocker'],
                     'contexts': [list(t) for t in targets], 'pending_contexts': [list(t) for t in pending],
                     'moves': moves, 'declaration_drift': drift, 'last_verified': f['last_verified'], 'owner': f['owner']})
    seen = {}
    for row in rows:
        face = (row['title'], row['platform'], row['stage'], row['missing'])
        if face in seen:
            raise SummaryError('open frontiers read identically on the landing: ' + seen[face] + ', ' + row['id'] +
                               '; declare a distinguishing "plain" line')
        seen[face] = row['id']
    rows.sort(key=lambda r: (r['declaration_drift'], r['blocked'], EFFORT_ORDER.get(r['effort'], 9), -len(r['contexts']),
                             STAGE_KEYS.index(r['stage']), r['id']))
    for n, row in enumerate(rows, 1):
        row['rank'] = n
    return rows


def direction_of(key, a, b):
    """up / down / scope for a changed measure. For a lower-is-better count whose
    denominator grew by at least the rise, the rise is newly declared scope (new
    frontiers, newly found unknowns), never a regression."""
    dv, dd = b['value'] - a['value'], b['denominator'] - a['denominator']
    if key in LOWER_IS_BETTER:
        if dv > 0 and dd >= dv:
            return 'scope'
        return 'up' if dv < 0 else 'down'
    return 'up' if dv > 0 else 'down'


def delta_classes(delta, base_metrics=None, head_metrics=None):
    """Split a comparison into progress, expanded scope, corrections and regressions."""
    if not delta:
        return {'progress': [], 'expanded_scope': [], 'corrections': [], 'regressions': [], 'metrics': []}
    corrections = set(delta.get('knowledge_corrections', []))
    newly = set(delta.get('newly_declared_cells', []))
    progress = []
    for key, label in (('capabilities_gained', 'capability stages gained'),
                       ('closed_first_bad_boundaries', 'first-bad-boundaries closed'),
                       ('runtime_certifications_gained', 'runtime certificates gained'),
                       ('moved_first_bad_boundaries', 'boundaries moved forward')):
        if delta.get(key):
            progress.append({'kind': key, 'label': label, 'count': len(delta[key])})
    advanced = [c for c in delta.get('advanced_cells', []) if c not in corrections]
    if advanced:
        progress.append({'kind': 'advanced_cells', 'label': 'cells advanced', 'count': len(advanced)})
    expanded = []
    if newly:
        expanded.append({'kind': 'newly_declared_cells', 'label': 'newly declared cells', 'count': len(newly)})
    new_frontiers = [c for c in delta.get('new_first_bad_boundaries', []) if c in newly]
    if new_frontiers:
        expanded.append({'kind': 'new_first_bad_boundaries', 'label': 'new frontiers declared', 'count': len(new_frontiers)})
    fixes = []
    if corrections:
        fixes.append({'kind': 'knowledge_corrections', 'label': 'claims withdrawn or downgraded', 'count': len(corrections)})
    regressions = []
    lost = delta.get('capabilities_lost', [])
    if lost:
        regressions.append({'kind': 'capabilities_lost', 'label': 'capability stages lost', 'count': len(lost)})
    regressed = [c for c in delta.get('regressed_cells', []) if c not in corrections]
    if regressed:
        regressions.append({'kind': 'regressed_cells', 'label': 'cells regressed', 'count': len(regressed)})
    metrics = []
    rows = {r['metric']: r for r in delta.get('metric_changes', [])}
    for key in DELTA_METRICS:
        r = rows.get(key)
        if not r or not r.get('after'):
            continue
        a, b = r.get('before'), r['after']
        if a is None:
            direction = 'new'
        elif b['value'] == a['value']:
            direction = 'scope' if b['denominator'] != a['denominator'] else 'same'
        else:
            direction = direction_of(key, a, b)
        metrics.append({'metric': key, 'before': a, 'after': b, 'direction': direction})
    return {'progress': progress, 'expanded_scope': expanded, 'corrections': fixes,
            'regressions': regressions, 'metrics': metrics}


def runtime_text(contexts, m):
    proven = [c['title'] + ' ' + c['platform'] for c in contexts.values() if c['stages']['runtime'] and c['stages']['edit']]
    partial = [c['title'] + ' ' + c['platform'] for c in contexts.values() if not c['stages']['runtime']
               and any(k.startswith('front-end') for k in c['runtime_kind'])]
    failed = [c['title'] + ' ' + c['platform'] for c in contexts.values() if not c['stages']['runtime']
              and any('FAILED' in k for k in c['runtime_kind'])]
    text = ', '.join(proven) or 'none proven'
    # Scoped and failed boots are listed as not counted, so they cannot be read as part of the number.
    rest = (['front end only: ' + ', '.join(partial)] if partial else []) + (['failed: ' + ', '.join(failed)] if failed else [])
    return text + ('. Not counted \u2014 ' + '; '.join(rest) if rest else '')


def headline(data, contexts):
    m = data['metrics']
    runtime = m.get('runtime_certified_contexts')
    return [
        {'id': 'knowledge', 'label': 'Vehicle knowledge',
         'value': m['vehicle_known_domain_cells']['value'], 'denominator': m['vehicle_known_domain_cells']['denominator'],
         'unit': 'vehicle domain cells known',
         'secondary': {'value': sum(u['knowledge']['state'] not in ('UNSEEN', 'IDENTIFIED') for u in data['units'] if u['unit_kind'] == 'format'),
                       'denominator': sum(u['unit_kind'] == 'format' for u in data['units']),
                       'unit': 'registered formats structured'},
         'explain': 'Research state. Domain cells are 19 vehicle families \u00d7 58 semantic domains; a known cell is inferred, measured or proven, and confidence stays visible. Formats are format-registry records whose layout is structured.'},
        {'id': 'editing', 'label': 'Vehicle editing',
         'value': m['native_edit_contexts']['value'], 'denominator': m['native_edit_contexts']['denominator'],
         'unit': 'vehicle title/platform contexts',
         'secondary': {'value': m['vehicle_geometry_contexts']['value'], 'denominator': m['vehicle_geometry_contexts']['denominator'],
                       'unit': 'decode and preview geometry'},
         'explain': 'Tooling state. A context is editable when its representative file returns a bounded native edit through the product route. Decoding is not editing.'},
        {'id': 'runtime', 'label': 'Vehicle runtime proof',
         'value': runtime['value'] if runtime else 0, 'denominator': runtime['denominator'] if runtime else 0,
         'unit': 'editable contexts booted with an edit',
         'secondary': {'text': runtime_text(contexts, m)},
         'explain': 'Proof state. Counts editable contexts where an edited asset was cold-booted in the game: historical Product Capability Contract journeys or cold-boot acceptance certificates. Parsing, previews, Blender runs and byte-exact rebuilds never count.'},
        {'id': 'frontiers', 'label': 'Vehicle frontiers',
         'value': m['open_first_bad_boundaries']['value'], 'denominator': m['open_first_bad_boundaries']['denominator'],
         'unit': 'open: the next step that still fails',
         'secondary': {'value': m['open_first_bad_boundaries']['denominator'] - m['open_first_bad_boundaries']['value'],
                       'denominator': m['open_first_bad_boundaries']['denominator'], 'unit': 'solved, kept visible'},
         'explain': 'A frontier (first bad boundary) names the last passing stage and the first failing one for a declared scope. Closed rows stay in the denominator.'},
    ]


def matrix(contexts):
    rows = []
    for title in TITLES:
        cells = []
        for platform in PLATFORMS:
            row = contexts.get((title, platform))
            cells.append(None if row is None else {
                'platform': platform, 'highest': row['highest'], 'stages': row['stages'],
                'profiles': row['profiles'], 'runtime_kind': row['runtime_kind']})
        rows.append({'title': title, 'cells': cells})
    return {'titles': list(TITLES), 'platforms': list(PLATFORMS), 'rows': rows}


def title_area(data, contexts):
    """Title x area overview. Vehicles use title/platform contexts (their highest
    pipeline stage over held platforms); every other area has no title-scoped
    capability population, so it shows research only: registry formats that list
    the title, structured / registered. Absence is `unmeasured`, never `none`."""
    units = data['units']
    frontiers = [u for u in _frontiers(data) if not u['frontier']['closed']]
    rows = []
    for title in TITLES:
        cells = []
        for ident, label, _, families in AREAS:
            if ident == 'vehicles':
                here = [c for c in contexts.values() if c['title'] == title]
                stages = [c['highest'] for c in here if c['highest']]
                best = max(stages, key=STAGE_KEYS.index) if stages else None
                worst = min(stages, key=STAGE_KEYS.index) if stages else None
                cells.append({'area': ident, 'kind': 'capability', 'highest': best, 'lowest': worst,
                              'platforms': sorted(c['platform'] for c in here),
                              'frontiers': sum(title in f['frontier']['title'] for f in frontiers
                                               if f['asset_family'] == 'vehicle')})
                continue
            formats = [u for u in units if u['unit_kind'] == 'format' and u['asset_family'] in families
                       and title in u['titles']]
            structured = sum(u['knowledge']['state'] not in ('UNSEEN', 'IDENTIFIED') for u in formats)
            cells.append({'area': ident, 'kind': 'research', 'value': structured, 'denominator': len(formats),
                          'state': cell_state([component(structured, len(formats), 'registered formats structured',
                                                         'core.formatregistry')])})
        rows.append({'title': title, 'cells': cells})
    return {'areas': [{'id': a[0], 'label': a[1]} for a in AREAS], 'rows': rows}


def summarize(data, maturity, populations, delta=None, history=()):
    contexts = vehicle_contexts(data, populations)
    return {
        'pipeline': [{'id': s, 'label': l, 'band': b, 'meaning': m} for s, l, b, m in PIPELINE],
        'bands': [{'id': b, 'label': l} for b, l in BANDS],
        'states': [{'id': k, 'glyph': g, 'meaning': m} for k, (g, m) in STATES.items()],
        'frontier_glyph': FRONTIER_GLYPH, 'blocker_glyph': BLOCKER_GLYPH,
        'headline': headline(data, contexts),
        'areas': area_rows(data, maturity, contexts),
        'vehicle_contexts': [dict(v, stages=dict(v['stages'])) for v in contexts.values()],
        'vehicle_matrix': matrix(contexts),
        'title_area': title_area(data, contexts),
        'frontiers': frontier_order(data, contexts, data['metrics']),
        'delta': delta_classes(delta),
        'history': list(history),
    }
