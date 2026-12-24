"""Local-only views compiled from Progress Atlas data, with no server or CDN.

The landing page answers "what is done, what is left, what next" from
`data['summary']` (progresssummary). It is rendered here, in Python, so it is
deterministic, testable, and legible with scripts off; the filterable data
explorer below it is the original script over the same embedded JSON.
"""
import html
import json
from pathlib import Path
from . import progressatlas as atlas, progresssummary as ps

HERE = Path(__file__).resolve().parent
E = lambda value: html.escape(str(value), quote=True)
GLYPH = {k: g for k, (g, _) in ps.STATES.items()}
STAGE_LABEL = {s: l for s, l, _, _ in ps.PIPELINE}
METRIC_LABEL = {
    'vehicle_geometry_contexts': 'Vehicle geometry contexts',
    'native_edit_contexts': 'Native edit contexts',
    'runtime_certified_contexts': 'Runtime-proven editable contexts',
    'runtime_acceptance_certificates': 'Cold-boot acceptance certificates',
    'population_zero_edit_certificates': 'Zero-edit population certificates',
    'b2_unclassified_vehicle_objects': 'Unexplained B2 vehicle objects',
    'vehicle_known_domain_cells': 'Known vehicle domain cells',
    'registered_codec_writers': 'Registered codec writers',
    'registered_codecs': 'Registered codecs',
    'declared_runtime_journeys': 'Historical runtime journeys',
    'open_first_bad_boundaries': 'Open first-bad-boundaries',
    'x360_native_uv_mutation_files': 'X360 UV mutation files',
    'recomp_runtime_witnesses': 'Recompilation runtime witnesses (not console)',
}


def num(n):
    return '{:,}'.format(n) if isinstance(n, int) else str(n)


def frac(row):
    return num(row['value']) + '\u2009/\u2009' + num(row['denominator'])


# -- verdicts -------------------------------------------------------------------------------

def verdict(area):
    """A three-word answer per area, derived only from its band states."""
    proof, tooling, research = area['proof_state'], area['tooling_state'], area['research_state']
    if proof == 'complete':
        return 'done', 'Runtime proven'
    if proof == 'partial':
        return 'proven-part', 'Proven in part'
    if tooling == 'complete':
        return 'usable', 'Usable'
    if tooling == 'partial':
        return 'usable-part', 'Partly usable'
    if research == 'complete':
        return 'understood', 'Understood, no tools'
    if research == 'partial':
        return 'researching', 'Partly understood'
    if research == 'none':
        return 'untouched', 'Identified only'
    return 'unmeasured', 'Not measured'


def component_text(comps):
    if not comps:
        return 'No population measures this stage.'
    return '\n'.join(frac(c) + ' ' + c['unit'] + ' \u2014 ' + c['source'] for c in comps)


def cell(c, area_label):
    stage = STAGE_LABEL[c['stage']]
    tip = [area_label + ' \u00b7 ' + stage + ': ' + ps.STATES[c['state']][1], component_text(c['components'])]
    extra = ''
    if c['frontiers']:
        tip.append('Open frontier here: ' + ', '.join(f.split('/', 1)[1] for f in c['frontiers']))
        extra = '<span class="fr" aria-hidden="true">' + ps.FRONTIER_GLYPH + '</span>'
    if c['blocked']:
        tip.append('Blocked: ' + ', '.join(f.split('/', 1)[1] for f in c['blocked']))
    # The blocker badge replaces the frontier arrow only when every open frontier here is blocked;
    # a stage with workable frontiers beside a blocked one is not blocked.
    if c['blocked'] and set(c['blocked']) == set(c['frontiers']):
        extra = '<span class="bk" aria-hidden="true">' + ps.BLOCKER_GLYPH + '</span>'
    label = stage + ': ' + c['state'] + (', frontier' if c['frontiers'] else '')
    return ('<td class="cell s-' + c['state'] + (' has-fr' if c['frontiers'] else '') + '" title="' + E('\n'.join(tip)) +
            '" aria-label="' + E(label) + '"><span class="g">' + GLYPH[c['state']] + '</span>' + extra + '</td>')


def band_header():
    pipe = ps.PIPELINE
    bands = []
    for band, label in ps.BANDS:
        span = sum(p[2] == band for p in pipe)
        bands.append('<th colspan="' + str(span) + '" class="band b-' + band + '">' + E(label) + '</th>')
    stages = ''.join('<th class="stage" title="' + E(m) + '">' + E(l) + '</th>' for _, l, _, m in pipe)
    return ('<thead><tr><th rowspan="2" class="area-h">Area</th>' + ''.join(bands) +
            '<th rowspan="2" class="verdict-h" title="Generated from the bands: Runtime proven, Usable (all tooling), Partly usable, Understood with no tools, Partly understood, Identified only">State</th><th rowspan="2" class="fr-h" title="Open first-bad-boundaries in this area">Open</th></tr>'
            '<tr>' + stages + '</tr></thead>')


VERDICT_ORDER = ('done', 'proven-part', 'usable', 'usable-part', 'understood', 'researching', 'untouched', 'unmeasured')


def ordered_areas(summary):
    """Strongest state first, so done and left separate at a glance; ties keep the
    declared area order. The order is a sort over states, not a score."""
    areas = list(summary['areas'])
    return sorted(areas, key=lambda a: (VERDICT_ORDER.index(verdict(a)[0]), areas.index(a)))


def area_map(summary):
    rows = []
    for area in ordered_areas(summary):
        key, text = verdict(area)
        cells = ''.join(cell(c, area['label']) for c in area['cells'])
        fr = ('<a class="frc" href="#frontiers" title="' + E(str(area['open_frontiers']) + ' open, ' + str(area['closed_frontiers']) + ' closed') + '">' +
              ps.FRONTIER_GLYPH + '\u2009' + str(area['open_frontiers']) + '</a>') if area['open_frontiers'] else '<span class="muted untr" title="No frontier is declared for this area yet: its gaps show in the cells but are not tracked as frontiers">untracked</span>'
        rows.append('<tr id="area-' + E(area['id']) + '"><th scope="row" class="area" title="' + E(area['label'] + ': measured over ' + area['basis']) + '"><a href="#detail-' + E(area['id']) + '">' + E(area['label']) + '</a><small>' + E(area['basis']) + '</small></th>' +
                    cells + '<td class="verdict v-' + key + '">' + E(text) + '</td><td class="fr-n">' + fr + '</td></tr>')
    return '<div class="scroll"><table class="areamap" aria-label="Area by pipeline stage">' + band_header() + '<tbody>' + ''.join(rows) + '</tbody></table></div>'


def legend(summary):
    items = []
    for state in summary['states']:
        items.append('<span class="lg"><span class="sw s-' + state['id'] + '"><span class="g">' + E(state['glyph']) + '</span></span>' +
                     E({'complete': 'complete', 'partial': 'partial', 'none': 'none yet',
                        'unmeasured': 'not measured'}[state['id']]) + '</span>')
    items.append('<span class="lg"><span class="sw s-none has-fr"><span class="fr">' + ps.FRONTIER_GLYPH + '</span></span>open frontier at this stage</span>')
    items.append('<span class="lg"><span class="sw s-none"><span class="bk">' + ps.BLOCKER_GLYPH + '</span></span>blocked</span>')
    items.append('<span class="lg" title="State column: green = tools exist (usable or proven); blue = research only; grey = identified only"><i class="vdot vd-tool"></i>tools exist <i class="vdot vd-res"></i>research only</span>')
    return '<div class="legend" aria-label="Legend">' + ''.join(items) + '</div>'


TILE_METRIC = {'knowledge': 'vehicle_known_domain_cells', 'editing': 'native_edit_contexts',
               'runtime': 'runtime_certified_contexts', 'frontiers': 'open_first_bad_boundaries'}


def tile_delta(summary, tile):
    """Change of this tile's measure since the latest milestone, from the generated delta."""
    key = TILE_METRIC[tile['id']]
    hist = summary['history']
    if not hist:
        return ''
    before = hist[-1]['metrics_before'].get(key)
    after = hist[-1]['metrics_after'].get(key)
    if not after:
        return ''
    if not before:
        return '<span class="td d-new" title="Measure newly declared since the milestone">new since ' + E(hist[-1]['label'].lower()) + '</span>'
    dv = after['value'] - before['value']
    dd = after['denominator'] - before['denominator']
    if not dv and not dd:
        return '<span class="td d-same">unchanged since sprint start</span>'
    if key == 'open_first_bad_boundaries':
        # Read as declared and solved, never as a bare change of an open count.
        solved = (after['denominator'] - after['value']) - (before['denominator'] - before['value'])
        return ('<span class="td d-scope" title="' + E(frac(before) + ' \u2192 ' + frac(after) + ' open') + '">' +
                E('%d new found \u00b7 %d solved since sprint start' % (dd, solved)) + '</span>')
    cls = 'd-' + ps.direction_of(key, before, after) if dv else 'd-scope'
    text = (('\u25b2 ' if cls == 'd-up' else '\u25bc ' if cls == 'd-down' else '\u25c7 ') +
            (('%+d' % dv) if dv else 'scope') + (' (denominator %+d)' % dd if dd else '') + ' since sprint start')
    return '<span class="td ' + cls + '" title="' + E(frac(before) + ' \u2192 ' + frac(after)) + '">' + E(text) + '</span>'


def tiles(summary):
    out = []
    for t in summary['headline']:
        sec = t['secondary']
        out.append('<div class="tile t-' + E(t['id']) + '" title="' + E(t['explain']) + '"><div class="tl">' + E(t['label']) +
                   '<span class="q" aria-hidden="true">?</span></div><div class="tv"><strong>' + num(t['value']) +
                   '</strong><span class="den">\u2009/\u2009' + num(t['denominator']) + '</span></div><div class="tu">' + E(t['unit']) +
                   '</div><div class="ts">' + (E(sec['text']) if 'text' in sec else frac(sec) + ' ' + E(sec['unit'])) + '</div>' + tile_delta(summary, t) + '</div>')
    return ('<p class="sub tcap">Headline numbers measure vehicles, the area traced from file to game; the grid below covers every area.</p>'
            '<div class="tiles">' + ''.join(out) + '</div>')


def stage_dots(stages, highest):
    dots = []
    for s in ps.STAGE_KEYS:
        if s == 'understand':
            continue
        dots.append('<i class="' + ('on' if stages[s] else 'off') + '" title="' + E(STAGE_LABEL[s] + (': yes' if stages[s] else ': not yet')) + '"></i>')
    return '<span class="dots">' + ''.join(dots) + '</span>'


def vehicle_matrix(summary, compact=True):
    m = summary['vehicle_matrix']
    head = '<thead><tr><th>Vehicles</th>' + ''.join('<th>' + E(p) + '</th>' for p in m['platforms']) + '</tr></thead>'
    rows = []
    for r in m['rows']:
        cells = []
        for c in r['cells']:
            if c is None:
                cells.append('<td class="vm-none" title="No held vehicle context for this title on this platform">\u00b7</td>')
                continue
            hi = c['highest']
            tip = r['title'] + ' / ' + c['platform'] + ' (' + ', '.join(c['profiles']) + ')\n' + \
                '\n'.join(('\u2713 ' if c['stages'][s] else '\u25cb ') + STAGE_LABEL[s] for s in ps.STAGE_KEYS if s != 'understand')
            if c['runtime_kind']:
                tip += '\nRuntime: ' + ', '.join(c['runtime_kind'])
            cells.append('<td class="vm hi-' + E(hi or 'none') + '" title="' + E(tip) + '">' + stage_dots(c['stages'], hi) +
                         '<span class="vml">' + E(STAGE_LABEL.get(hi, '\u2014')) + '</span></td>')
        rows.append('<tr><th scope="row">' + E(r['title']) + '</th>' + ''.join(cells) + '</tr>')
    caption = ('<caption>Highest stage per held title/platform vehicle context; dots are Decode \u00b7 View \u00b7 Export \u00b7 Rebuild \u00b7 Edit \u00b7 Author \u00b7 Runtime.</caption>')
    return '<div class="scroll"><table class="vmatrix">' + caption + head + '<tbody>' + ''.join(rows) + '</tbody></table></div>'


def frontier_line(f):
    moves = ''
    if f['moves']:
        mv = f['moves']
        moves = ({'native_edit_contexts': 'Native editing', 'runtime_certified_contexts': 'Runtime proven'}.get(mv['metric'], METRIC_LABEL.get(mv['metric'], mv['metric'])) +
                 ' ' + num(mv['before']) + ' \u2192 ' + num(mv['after']) + '\u2009/\u2009' + num(mv['denominator']))
    ctx = len(f['contexts'])
    unlock = str(ctx) + ' title/platform context' + ('' if ctx == 1 else 's')
    return moves, unlock


def frontier_panel(summary, limit=6):
    items = []
    for f in summary['frontiers'][:limit]:
        moves, unlock = frontier_line(f)
        flag = ''
        if f['declaration_drift']:
            flag = '<span class="drift" title="The representative gate already passes for every named context; the declaration has not been closed yet">gate passes \u2014 review</span>'
        elif f['blocked']:
            flag = '<span class="blocked">' + ps.BLOCKER_GLYPH + ' blocked</span>'
        items.append('<li><span class="rk">' + str(f['rank']) + '</span><div class="fb"><div class="ft"><a href="#fr-' + E(f['id'].split('/', 1)[1]) + '">' +
                     E(f['title'] + ' \u00b7 ' + f['platform']) + '</a><span class="chip st-' + E(f['stage']) + '">' + E(STAGE_LABEL[f['stage']]) +
                     '</span>' + flag + '</div><div class="fx" title="' + E('Last passing: ' + f['last_passing_stage'].replace('_', ' ') + '\nFirst failing: ' +
                     f['first_bad_boundary'].replace('_', ' ') + '\n' + f['reason']) + '"><b>' + ps.FRONTIER_GLYPH + '</b> ' + E(f['missing'][:1].upper() + f['missing'][1:]) +
                     '</div><div class="fi">' + E(moves or ('Unlocks ' + unlock)) +
                     (' \u00b7 ' + E(unlock) if moves else '') + ' \u00b7 ' + E(f['effort']) + '</div></div></li>')
    total = len(summary['frontiers'])
    return ('<section class="panel" aria-labelledby="nf"><h2 id="nf">Next frontiers</h2><p class="sub">Cheapest first: game boots still owed, then bounded research, then large work; '
            'ties go to the one that unlocks more title/platform contexts.</p><ol class="nf">' + ''.join(items) + '</ol><a class="more" href="#frontiers">All ' + str(total) +
            ' open frontiers \u2192</a></section>')


def delta_panel(summary):
    d = summary['delta']
    hist = summary['history']
    since = hist[-1] if hist else None
    rows = []
    for m in d['metrics']:
        a, b = m['before'], m['after']
        arrow = {'up': '\u25b2', 'down': '\u25bc', 'new': '\u2726', 'scope': '\u25c7', 'same': '='}[m['direction']]
        before = (frac(a) if a else 'new')
        rows.append('<li class="dm d-' + m['direction'] + '"><span class="ar">' + arrow + '</span><span class="ml">' + E(METRIC_LABEL.get(m['metric'], m['metric'])) +
                    '</span><span class="mv">' + before + ' \u2192 ' + frac(b) + '</span></li>')
    if not rows:
        rows.append('<li class="dm d-same"><span class="ar">=</span><span class="ml">No headline measure changed yet</span></li>')
    groups = []
    for key, label in (('progress', 'Progress'), ('expanded_scope', 'Expanded scope'), ('corrections', 'Corrections'), ('regressions', 'Regressions')):
        items = d[key]
        text = ', '.join(num(i['count']) + ' ' + i['label'] for i in items) if items else 'none'
        groups.append('<div class="dg g-' + key + '"><b>' + label + '</b> ' + E(text) + '</div>')
    previous = ''
    if len(hist) > 1:
        p = hist[-2]
        parts = []
        for k in ('vehicle_geometry_contexts', 'native_edit_contexts', 'population_zero_edit_certificates'):
            a, b = p['metrics_before'].get(k), p['metrics_after'].get(k)
            if a and b and a['value'] != b['value']:
                parts.append(METRIC_LABEL[k].lower() + ' ' + num(a['value']) + '\u2192' + num(b['value']))
        previous = '<p class="prev">Previous milestone, ' + E(p['label']) + ': ' + E('; '.join(parts) or 'no headline change') + '. <a href="#history">History \u2192</a></p>'
    head = 'Since ' + (E(since['label']) + ' start (' + E(since['as_of']) + ')' if since else 'baseline')
    return ('<section class="panel" aria-labelledby="dp"><h2 id="dp">Since previous snapshot</h2><p class="sub">' + head + '</p><ul class="dl">' + ''.join(rows) +
            '</ul>' + ''.join(groups) + previous + '</section>')


# -- deeper sections -----------------------------------------------------------------------

def pipeline_strip(f):
    chips = ['<span class="pp ok">\u2713 ' + E(s.replace('_', ' ')) + '</span>' for s in f['passed']]
    chips.append('<span class="pp bad">' + ps.FRONTIER_GLYPH + ' ' + E(f['first_bad_boundary'].replace('_', ' ')) + '</span>')
    after = ps.STAGE_KEYS[ps.STAGE_KEYS.index(f['stage']) + 1:]
    chips.extend('<span class="pp todo">\u25cb ' + E(STAGE_LABEL[s]) + '</span>' for s in after)
    return '<div class="pipe">' + ''.join(chips) + '</div>'


def frontier_cards(summary, data):
    cards = []
    for f in summary['frontiers']:
        moves, unlock = frontier_line(f)
        status = ('Gate already passes for every named context: the declaration is due for review.' if f['declaration_drift']
                  else 'Blocked: ' + f['blocker_type'] if f['blocked'] else f['blocker_type'].replace('_', ' ').lower())
        cards.append('<article class="fcard" id="fr-' + E(f['id'].split('/', 1)[1]) + '"><header><span class="rk">' + str(f['rank']) + '</span><h3>' +
                     E(f['title'] + ' \u00b7 ' + f['platform']) + '</h3><span class="chip st-' + E(f['stage']) + '">' + E(STAGE_LABEL[f['stage']]) +
                     '</span></header>' + pipeline_strip(f) + '<dl><dt>First failure</dt><dd>' + E(f['reason']) + '</dd><dt>Unlocks</dt><dd>' + E(unlock) +
                     (' \u2014 ' + E(', '.join(t[0] + ' ' + t[1] for t in f['contexts'])) if f['contexts'] else '') + (('<br>' + E(moves)) if moves else '') +
                     '</dd><dt>Effort / type</dt><dd>' + E(f['effort'] + ' \u00b7 ' + status) + '</dd><dt>Last touched</dt><dd>' + E(f['last_verified']) +
                     ' \u00b7 owner <a href="' + E(doc_href(f['owner'])) + '">' + E(f['owner']) + '</a></dd></dl></article>')
    closed = [u for u in data['units'] if u['unit_kind'] == 'frontier' and u['frontier']['closed']]
    closed_rows = ''.join('<li>\u2713 <b>' + E(u['frontier']['title'] + ' \u00b7 ' + u['frontier']['platform']) + '</b> ' +
                          E(u['frontier']['domain'].replace('_', ' ')) + ' \u2014 ' + E(u['frontier']['blocker']) + '</li>' for u in closed)
    return ('<section id="frontiers" class="deep"><h2>Frontiers</h2><p class="sub">Each card: the stages that pass (\u2713), the first failing operation (' + ps.FRONTIER_GLYPH +
            '), and the summary stages still ahead (\u25cb). Unlock counts come from each row\u2019s declared profiles; \u201cmoves\u201d is computed from the current measures.</p>'
            '<div class="fgrid">' + ''.join(cards) + '</div><h3>Closed, kept visible (' + str(len(closed)) + ')</h3><ul class="closed">' + closed_rows + '</ul></section>')


def doc_href(path):
    if path.startswith(('http://', 'https://')):
        return path
    if path.startswith('Software/'):
        return '../../' + path[9:]
    return '../../../Reversing/Documentation/' + path.replace('Documentation/', '', 1)


def vehicles_section(summary):
    rows = []
    for c in summary['vehicle_contexts']:
        cells = ''.join('<td class="cell ' + ('s-complete' if c['stages'][s] else 's-none') + '" title="' + E('\n'.join(c['sources'][s]) or 'no source') +
                        '"><span class="g">' + ('\u2713' if c['stages'][s] else '\u25cb') + '</span></td>'
                        for s in ps.STAGE_KEYS if s != 'understand')
        rows.append('<tr><th scope="row">' + E(c['title'] + ' \u00b7 ' + c['platform']) + '<small>' + E(', '.join(c['profiles'])) + '</small></th>' + cells +
                    '<td>' + E(', '.join(c['runtime_kind']) or '\u2014') + '</td></tr>')
    head = '<thead><tr><th>Context</th>' + ''.join('<th>' + E(STAGE_LABEL[s]) + '</th>' for s in ps.STAGE_KEYS if s != 'understand') + '<th>Runtime evidence</th></tr></thead>'
    return ('<section id="vehicles" class="deep"><h2>Vehicles by title and platform</h2><p class="sub">Representative gates, population receipts and Product Capability Contracts, '
            'per held title/platform. Hover a cell for its source. Runtime counts only edited assets cold-booted in the game.</p>' + vehicle_matrix(summary) +
            '<div class="scroll"><table class="ctx">' + head + '<tbody>' + ''.join(rows) + '</tbody></table></div></section>')


def areas_section(summary):
    out = []
    for a in summary['areas']:
        key, text = verdict(a)
        lines = []
        for c in a['cells']:
            comps = '; '.join(frac(x) + ' ' + x['unit'] for x in c['components']) or 'not measured'
            lines.append('<tr><td>' + E(STAGE_LABEL[c['stage']]) + '</td><td class="cell s-' + c['state'] + '"><span class="g">' + GLYPH[c['state']] +
                         '</span></td><td>' + E(comps) + '</td><td class="src">' + E('; '.join(x['source'] for x in c['components'])) + '</td></tr>')
        out.append('<details class="adet" id="detail-' + E(a['id']) + '"><summary><b>' + E(a['label']) + '</b> <span class="v-' + key + '">' + E(text) + '</span> \u00b7 ' +
                   str(a['open_frontiers']) + ' open frontier' + ('' if a['open_frontiers'] == 1 else 's') + ' \u00b7 asset kinds: ' +
                   E(', '.join(a['asset_kinds']) or 'none') + ' \u00b7 registry families: ' + E(', '.join(a['families']) or 'none') +
                   '</summary><table class="comp"><thead><tr><th>Stage</th><th>State</th><th>Measured</th><th>Source</th></tr></thead><tbody>' + ''.join(lines) + '</tbody></table></details>')
    return ('<section id="areas" class="deep"><h2>Areas in detail</h2><p class="sub">Every cell lists its own numerator, denominator and source. Components from different populations are '
            'shown side by side; only their states combine.</p>' + ''.join(out) + '</section>')


def titles_section(summary):
    ta = summary['title_area']
    head = '<thead><tr><th>Title</th>' + ''.join('<th>' + E(a['label']) + '</th>' for a in ta['areas']) + '</tr></thead>'
    rows = []
    for r in ta['rows']:
        cells = []
        for c in r['cells']:
            if c['kind'] == 'capability':
                hi = c['highest']
                tip = 'Vehicle contexts: ' + (', '.join(c['platforms']) or 'none held') + '\nHighest: ' + STAGE_LABEL.get(hi, '\u2014') + \
                    '\nLowest: ' + STAGE_LABEL.get(c['lowest'], '\u2014') + '\nOpen vehicle frontiers naming this title: ' + str(c['frontiers'])
                cells.append('<td class="tc hi-' + E(hi or 'none') + '" title="' + E(tip) + '">' + E(STAGE_LABEL.get(hi, '\u2014')) +
                             ('<span class="fr">' + ps.FRONTIER_GLYPH + '</span>' if c['frontiers'] else '') + '</td>')
            else:
                tip = 'Research only: ' + frac(c) + ' registered formats listing this title are structured. No title-scoped capability population exists for this area.'
                cells.append('<td class="cell s-' + c['state'] + '" title="' + E(tip) + '"><span class="g">' + GLYPH[c['state']] + '</span>' +
                             ('<small>' + frac(c) + '</small>' if c['denominator'] else '') + '</td>')
        rows.append('<tr><th scope="row">' + E(r['title']) + '</th>' + ''.join(cells) + '</tr>')
    return ('<section id="titles" class="deep"><h2>Titles \u00d7 areas</h2><p class="sub">Vehicles show the highest pipeline stage over held platforms. Every other area has no '
            'title-scoped capability population yet, so it shows research only (registry formats listing the title); \u201c?\u201d means nothing is registered, not that nothing exists.</p>'
            '<div class="scroll"><table class="tarea">' + head + '<tbody>' + ''.join(rows) + '</tbody></table></div></section>')


def runtime_section(data, summary):
    certs = [u for u in data['units'] if u['unit_kind'] == 'certificate']
    runtime = [u for u in data['units'] if u['unit_kind'] == 'vehicle_context' and u['capabilities']['runtime_verified']['state'] != 'NOT_MEASURED']
    rows = ''.join('<tr><td>' + E(u['label']) + '</td><td>' + E(u['capabilities']['runtime_verified']['state']) + '</td><td>' +
                   E(', '.join(u['certificate_ids'])) + '</td></tr>' for u in runtime)
    contracts = [u for u in data['units'] if u['unit_kind'] == 'product_contract' and u['capabilities']['runtime_verified']['state'] != 'NOT_MEASURED']
    crow = ''.join('<tr><td>' + E(u['label']) + '</td><td>' + E(u['capabilities']['runtime_verified']['state']) + '</td><td>' + E(', '.join(u['certificate_ids'])) +
                   '</td></tr>' for u in contracts)
    cert_rows = ''.join('<tr><td>' + E(u['id'].split('/', 1)[1]) + '</td><td>' + E(u['certificate']['result']) + '</td><td>' + E(u['certificate']['artifact_binding']) +
                        '</td><td>' + E(u['last_verified'] or '') + '</td></tr>' for u in certs)
    m = data['metrics']['runtime_certified_contexts']
    return ('<section id="runtime" class="deep"><h2>Runtime certification</h2><p class="sub">' + frac(m) + ' natively editable contexts have an edited asset cold-booted in the game. '
            'Historical contract journeys stay historical; artifact bindings are MATCH, STALE or UNAVAILABLE and never certify this checkout. A cold-boot acceptance certificate names its '
            'vehicle context in <code>runtime_context</code>.</p><h3>Cold-boot acceptance certificates</h3><table class="plain"><thead><tr><th>Vehicle context</th><th>State</th><th>Certificates</th></tr></thead><tbody>' +
            (rows or '<tr><td colspan="3">None yet.</td></tr>') + '</tbody></table><h3>Product Capability Contract runtime stages</h3><table class="plain"><thead><tr><th>Contract</th><th>Runtime</th><th>Journeys</th></tr></thead><tbody>' +
            crow + '</tbody></table><h3>All certificates</h3><table class="plain"><thead><tr><th>Certificate</th><th>Result</th><th>Artifact binding</th><th>Measured</th></tr></thead><tbody>' +
            cert_rows + '</tbody></table></section>')


def routes_section(data):
    """Scoped cells that no representative gate or contract stage states.

    An authoring route declared by hand (a track built from sources) and a
    contract cell filled by a dated assertion are drawn here, each with the
    scope it was verified under and when, so neither is read as a count."""
    rows = []
    for u in data['units']:
        scopes = u.get('cell_scopes') or {}
        if u['unit_kind'] != 'authoring_route' and not scopes:
            continue
        for stage, c in u['capabilities'].items():
            if stage not in scopes:
                continue
            when = scopes[stage].get('last_verified') or u['last_verified'] or ''
            rows.append('<tr><td>' + E(u['label']) + '</td><td>' + E(stage.replace('_', ' ')) + '</td><td>' + E(c['state']) +
                        '</td><td>' + E(scopes[stage]['scope']) + '</td><td>' + E(when) + '</td></tr>')
        if u['unit_kind'] == 'authoring_route' and u.get('blocker'):
            rows.append('<tr><td>' + E(u['label']) + '</td><td>open</td><td>' + E(u['blocker']['type']) + '</td><td>' +
                        E(u['blocker']['reason']) + '</td><td>' + E(u['last_verified'] or '') + '</td></tr>')
    if not rows:
        return ''
    return ('<section id="routes" class="deep"><h2>Scoped authoring routes</h2><p class="sub">Cells stated by a dated, hash-pinned declaration where no '
            'representative gate or contract stage exists. SCOPED_PROOF holds only inside the scope beside it; PARTIAL_RUNTIME is shown and never '
            'counted. None of these enters a meter above.</p><table class="plain"><thead><tr><th>Route</th><th>Cell</th><th>State</th><th>Scope</th>'
            '<th>Verified</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table></section>')


def external_section(data):
    """Drill-down only: how external-recompilation findings classify per domain (never a measure)."""
    x = data.get('external')
    if not x:
        return ''
    cls = x['classes']
    head = ''.join('<th>' + E(x['class_labels'][c]) + '</th>' for c in cls)
    rows = ''.join('<tr><th scope="row">' + E(d['domain']) + ((' <small>' + E(d['area']) + '</small>') if d.get('area') else '') + '</th>' +
                   ''.join('<td>' + num(d['counts'][c]) + '</td>' for c in cls) + '</tr>' for d in x['domains'])
    total = '<tr><th scope="row">all</th>' + ''.join('<td>' + num(x['totals'][c]) + '</td>' for c in cls) + '</tr>'
    repos = ''.join('<tr><th scope="row">' + E(r) + '</th>' + ''.join('<td>' + num(v[c]) + '</td>' for c in cls) + '</tr>'
                    for r, v in x['by_repo'].items())
    srcs = ''.join('<li><code>' + E(s['id'] or '') + '</code> ' + E((s.get('commit') or '')[:12]) + ' · ' + E(s.get('license') or 'no license') +
                   ' · ' + E(s.get('reuse') or '') + '</li>' for s in x['sources'])
    return ('<section id="external" class="deep"><h2>External corroboration</h2><p class="sub">' + E(x['notice']) + ' Evidence classes: ' +
            E(', '.join(x['evidence_classes'])) + '.</p>' + ('<ul class="plain">' + srcs + '</ul>' if srcs else '') +
            '<h3>By domain</h3><div class="scroll"><table class="plain"><thead><tr><th>Domain</th>' + head + '</tr></thead><tbody>' + rows + total +
            '</tbody></table></div><h3>By source</h3><div class="scroll"><table class="plain"><thead><tr><th>Repository</th>' + head +
            '</tr></thead><tbody>' + repos + '</tbody></table></div></section>')


def changes_section(summary):
    d = summary['delta']
    groups = []
    for key, label, note in (('progress', 'Progress', 'capability gained, boundaries closed or moved, cells advanced'),
                             ('expanded_scope', 'Expanded scope', 'new populations or frontiers declared; never a regression'),
                             ('corrections', 'Corrections / withdrawn claims', 'downgraded knowledge kept with the superseded claim'),
                             ('regressions', 'Regressions', 'positive stages lost or cells regressed without a correction record')):
        items = ''.join('<li>' + num(i['count']) + ' ' + E(i['label']) + '</li>' for i in d[key]) or '<li class="muted">none</li>'
        groups.append('<div class="cg g-' + key + '"><h3>' + E(label) + '</h3><p class="sub">' + E(note) + '</p><ul>' + items + '</ul></div>')
    rows = ''.join('<tr class="d-' + m['direction'] + '"><td>' + E(METRIC_LABEL.get(m['metric'], m['metric'])) + '</td><td>' + (frac(m['before']) if m['before'] else 'undeclared') +
                   '</td><td>' + frac(m['after']) + '</td><td>' + E(m['direction']) + '</td></tr>' for m in d['metrics'])
    since = summary['history'][-1] if summary['history'] else None
    link = ('<a href="' + E(since['delta_file']) + '">' + E(since['delta_file']) + '</a>') if since else ''
    return ('<section id="changes" class="deep"><h2>Recent changes</h2><p class="sub">Generated comparison with the latest immutable milestone snapshot (' + link +
            '). A newly discovered unknown is expanded scope, not a regression.</p><div class="cgrid">' + ''.join(groups) +
            '</div><table class="plain"><thead><tr><th>Measure</th><th>Before</th><th>After</th><th>Direction</th></tr></thead><tbody>' + rows + '</tbody></table></section>')


def history_section(summary):
    rows = []
    for h in summary['history']:
        cells = []
        for k in ('vehicle_geometry_contexts', 'native_edit_contexts', 'runtime_certified_contexts', 'population_zero_edit_certificates', 'open_first_bad_boundaries'):
            a, b = h['metrics_before'].get(k), h['metrics_after'].get(k)
            cells.append('<td>' + (frac(a) if a else '\u2014') + ' \u2192 ' + (frac(b) if b else '\u2014') + '</td>')
        rows.append('<tr><th scope="row">' + E(h['label']) + '<small>' + E(h['as_of'] + ' \u2192 ' + h['until']) + '</small></th>' + ''.join(cells) +
                    '<td><a href="' + E(h['delta_file']) + '">delta</a></td></tr>')
    head = ''.join('<th>' + E(METRIC_LABEL[k]) + '</th>' for k in ('vehicle_geometry_contexts', 'native_edit_contexts', 'runtime_certified_contexts', 'population_zero_edit_certificates', 'open_first_bad_boundaries'))
    return ('<section id="history" class="deep"><h2>Historical snapshots</h2><p class="sub">Milestone snapshots are immutable (<code>baselines/</code>); each row compares a milestone with the next, the last with HEAD.</p>'
            '<div class="scroll"><table class="plain"><thead><tr><th>Milestone</th>' + head + '<th></th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div></section>')


def landing(data):
    s = data['summary']
    return ('<section id="overview" class="overview">' + tiles(s) + '<div class="grid"><section class="mapcard" aria-labelledby="wm"><div class="maphead"><h2 id="wm">What is done, what is left</h2>' +
            legend(s) + '</div>' + area_map(s) + vehicle_matrix(s) + '</section><div class="side">' + frontier_panel(s) + delta_panel(s) + '</div></div></section>')


# -- README figure -------------------------------------------------------------------------

SVG_FILL = {'complete': '#2f8f4e', 'partial': '#a8d5b5', 'none': '#ffffff', 'unmeasured': '#eceae4'}
SVG_INK = {'complete': '#ffffff', 'partial': '#14532d', 'none': '#6b6a66', 'unmeasured': '#8a8984'}


def overview_svg(data):
    s = data['summary']
    W, H = 1200, 720
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" role="img" aria-labelledby="title desc">' % (W, H, W, H),
           '<title id="title">SRC classic Burnout reverse-engineering progress</title>',
           '<desc id="desc">Areas by pipeline stage: check = complete, half circle = partial, circle = none yet, question mark = not measured, arrow = open frontier. '
           'Counts refer to registered populations, not all engine knowledge.</desc>',
           '<defs><pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="6" height="6" fill="#f3f2ee"/><line x1="0" y1="0" x2="0" y2="6" stroke="#d6d4cc" stroke-width="2"/></pattern></defs>',
           '<rect width="%d" height="%d" fill="#fbfaf7"/>' % (W, H),
           '<g font-family="Segoe UI,Arial,sans-serif" fill="#1b1b19">',
           '<text x="24" y="38" font-size="22" font-weight="600">SRC \u2014 classic Burnout reverse-engineering progress</text>',
           '<text x="24" y="60" font-size="13" fill="#52514e">As of ' + E(data['as_of']) + ' \u00b7 generated from canonical sources \u00b7 no overall percentage; each count names its population</text>']
    x = 24
    for t in s['headline']:
        out.append('<text x="%d" y="100" font-size="12" fill="#52514e">%s</text>' % (x, E(t['label'].upper())))
        out.append('<text x="%d" y="128" font-size="26" font-weight="600">%s<tspan font-size="16" fill="#52514e"> / %s</tspan></text>' % (x, num(t['value']), num(t['denominator'])))
        out.append('<text x="%d" y="146" font-size="12" fill="#52514e">%s</text>' % (x, E(t['unit'])))
        x += 290
    top, left, cw, ch = 182, 214, 52, 28
    bands = {'research': (0, 2), 'tooling': (2, 7), 'proof': (7, 8)}
    for band, (a, b) in bands.items():
        out.append('<text x="%.1f" y="%d" font-size="11" font-weight="600" fill="#52514e" text-anchor="middle">%s</text>' % (left + (a + b) / 2 * cw, top - 22, band.upper()))
        out.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#c3c2b7"/>' % (left + a * cw + 3, top - 17, left + b * cw - 3, top - 17))
    for i, (st, label, _, _) in enumerate(ps.PIPELINE):
        out.append('<text x="%d" y="%d" font-size="11" fill="#52514e" text-anchor="middle">%s</text>' % (left + i * cw + cw // 2, top - 4, E(label)))
    for r, area in enumerate(ordered_areas(s)):
        y = top + 4 + r * (ch + 3)
        out.append('<text x="24" y="%d" font-size="13">%s</text>' % (y + 19, E(area['label'])))
        for i, c in enumerate(area['cells']):
            fill = 'url(#hatch)' if c['state'] == 'unmeasured' else SVG_FILL[c['state']]
            stroke = '#c3c2b7' if c['state'] in ('none', 'unmeasured') else SVG_FILL[c['state']]
            out.append('<rect x="%d" y="%d" width="%d" height="%d" rx="3" fill="%s" stroke="%s"/>' % (left + i * cw + 2, y, cw - 4, ch, fill, stroke))
            out.append('<text x="%d" y="%d" font-size="14" text-anchor="middle" fill="%s">%s</text>' % (left + i * cw + cw // 2, y + 19, SVG_INK[c['state']], GLYPH[c['state']]))
            if c['frontiers']:
                out.append('<circle cx="%d" cy="%d" r="7" fill="#b45309"/><text x="%d" y="%d" font-size="10" text-anchor="middle" fill="#ffffff">%s</text>' %
                           (left + (i + 1) * cw - 6, y + 4, left + (i + 1) * cw - 6, y + 7.5, ps.FRONTIER_GLYPH))
        key, text = verdict(area)
        out.append('<text x="%d" y="%d" font-size="12" fill="#3d3c39">%s</text>' % (left + 8 * cw + 12, y + 19, E(text)))
    fx = 760
    out.append('<text x="%d" y="%d" font-size="15" font-weight="600">Next frontiers</text>' % (fx, top - 4))
    for n, f in enumerate(s['frontiers'][:5]):
        y = top + 22 + n * 62
        moves, unlock = frontier_line(f)
        out.append('<text x="%d" y="%d" font-size="13" font-weight="600">%d. %s</text>' % (fx, y, f['rank'], E(f['title'] + ' \u00b7 ' + f['platform'])))
        out.append('<text x="%d" y="%d" font-size="12" fill="#3d3c39">%s %s</text>' % (fx + 16, y + 18, ps.FRONTIER_GLYPH, E((STAGE_LABEL[f['stage']] + ': ' + f['first_bad_boundary'].replace('_', ' '))[:56])))
        out.append('<text x="%d" y="%d" font-size="12" fill="#52514e">%s</text>' % (fx + 16, y + 35, E((moves or ('Unlocks ' + unlock))[:60])))
    out.append('<text x="24" y="%d" font-size="12" fill="#52514e">\u2713 complete \u00b7 \u25d0 partial \u00b7 \u25cb none yet \u00b7 ? not measured \u00b7 %s open frontier \u00b7 Open the local index.html for evidence, denominators and drill-downs.</text>' % (H - 18, ps.FRONTIER_GLYPH))
    out.append('</g></svg>')
    return '\n'.join(out) + '\n'


def badge(label, value):
    left = max(90, len(label) * 7 + 14); right = max(60, len(value) * 7 + 14)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{left+right}" height="24" role="img" aria-label="{html.escape(label+": "+value,quote=True)}">'
            f'<rect width="{left+right}" height="24" rx="4" fill="#355f78"/><path d="M0 4Q0 0 4 0H{left}V24H4Q0 24 0 20Z" fill="#263344"/>'
            f'<g fill="#fff" font-family="Segoe UI,Arial,sans-serif" font-size="12" text-anchor="middle"><text x="{left/2}" y="16">{html.escape(label)}</text>'
            f'<text x="{left+right/2}" y="16">{html.escape(value)}</text></g></svg>\n')


def render(data, delta=None, history=()):
    data = dict(data)
    summary = dict(data['summary'])
    summary['delta'] = ps.delta_classes(delta)
    summary['history'] = list(history)
    data['summary'] = summary
    template = (HERE / 'progress_template.html').read_text(encoding='utf-8')
    payload = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<', r'\u003c').replace('\u2028', r'\u2028').replace('\u2029', r'\u2029')
    changes = json.dumps(delta or {}, ensure_ascii=False, separators=(',', ':')).replace('<', r'\u003c')
    snap = (history[-1]['milestone'] if history else 'baseline')
    meta = ('As of ' + E(data['as_of']) + ' \u00b7 sources <code title="' + E(data['source_digest']) + '">' + E(data['source_digest'][:12]) + '</code> \u00b7 compared with <code>' +
            E(snap) + '</code>')
    text = (template.replace('@@META@@', meta)
            .replace('@@LANDING@@', landing(data))
            .replace('@@DEEP@@', frontier_cards(summary, data) + vehicles_section(summary) + areas_section(summary) + titles_section(summary) +
                     runtime_section(data, summary) + routes_section(data) + external_section(data) + changes_section(summary) + history_section(summary))
            .replace('@@PROGRESS_DATA@@', payload).replace('@@PROGRESS_DELTA@@', changes))
    pages = {'progress.json': atlas.canonical_json(data), 'progress.svg': overview_svg(data), 'index.html': text}
    labels = {'vehicle_geometry_contexts': 'vehicle geometry contexts',
              'native_edit_contexts': 'native edit contexts',
              'runtime_certified_contexts': 'runtime-proven contexts',
              'declared_runtime_journeys': 'historical runtime journeys',
              'registered_codec_writers': 'registered codec writers'}
    for key, label in labels.items():
        row = data['metrics'][key]
        pages['badges/' + key + '.svg'] = badge(label, str(row['value']) + '/' + str(row['denominator']))
    return pages
