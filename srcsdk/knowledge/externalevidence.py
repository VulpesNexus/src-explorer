"""External-recompilation evidence: an Atlas drill-down layer, never a measure.

Independent recompilations of the original executables are a witness class of
their own. They encode many assumptions that survived execution, but they are
not the original game and not this project's evidence:

    EXTERNAL_RECOMP_OBSERVED   a behaviour or rule a recompilation states or exhibits
    RECOMP_RUNTIME             an SRC experiment run inside a recompilation's runtime
    ORIGINAL_RUNTIME_OBSERVED  the original executable on a console or emulator

Neither of the first two ever certifies a runtime context. An external finding
moves an ordinary Atlas cell only after it has been verified on held bytes and
landed through the usual owners (a codec, a frontier declaration, a correlation
cell, a certificate); this module only reports how the ledger classifies each
finding per domain, so a reader can see what is SRC-only, independently
corroborated, contradicted, or still an unverified lead.

Input: the harvest ledger (schema srcsdk/external-recomp-ledger/1), kept at
Documentation/external/EXTERNAL_RECOMP_EVIDENCE_LEDGER.json.
"""
from __future__ import annotations

import collections

SCHEMA = 'srcsdk/external-recomp-ledger/1'

EVIDENCE_CLASSES = ('EXTERNAL_RECOMP_OBSERVED', 'RECOMP_RUNTIME', 'ORIGINAL_RUNTIME_OBSERVED')

#: Ledger verdict -> drill-down class. Every verdict the ledger allows is named.
CLASS_OF = {
    'NEW_CORROBORATION': 'corroborated',
    'ALREADY_KNOWN_IDENTICAL': 'corroborated',
    'NEW_FACT': 'new_fact',
    'ALREADY_KNOWN_STRONGER_SRC': 'src_stronger',
    'STALE_EXTERNAL': 'src_stronger',
    'CONTRADICTION': 'contradiction',
    'NEW_IMPLEMENTATION_LEAD': 'lead',
    'UNVERIFIABLE': 'lead',
    'LICENSING_RESTRICTED_IMPLEMENTATION': 'lead',
    'IRRELEVANT': 'irrelevant',
}
CLASSES = ('new_fact', 'corroborated', 'src_stronger', 'contradiction_resolved',
           'contradiction_open', 'lead', 'irrelevant')
CLASS_LABEL = {
    'new_fact': 'new fact, verified on held bytes',
    'corroborated': 'independently corroborated',
    'src_stronger': 'SRC already stronger / external stale',
    'contradiction_resolved': 'contradiction adjudicated',
    'contradiction_open': 'contradiction open',
    'lead': 'external lead, not yet verified',
    'irrelevant': 'irrelevant to SRC',
}

#: Ledger subsystem -> Atlas area id (summary areas). Unlisted subsystems are
#: reported under their own name with no area.
AREA_OF = {
    'vehicle': 'vehicles', 'world': 'tracks', 'track': 'tracks', 'traffic': 'traffic',
    'texture': 'textures', 'audio': 'audio', 'executable': 'executables',
    'function-map': 'executables', 'method': 'executables', 'renderer': 'textures',
    'frontend': 'frontend', 'save': 'saves', 'collision': 'collision',
    'runtime-harness': 'executables', 'input': 'executables', 'file-io': 'executables',
    'gameplay': 'gameplay', 'camera': 'cameras', 'video': 'video',
}

UNRESOLVED = ('unresolved', 'still unresolved', 'open')


class ExternalEvidenceError(ValueError):
    pass


def classify(row):
    """The drill-down class of one ledger finding."""
    verdict = row.get('verdict')
    if verdict not in CLASS_OF:
        raise ExternalEvidenceError('unknown verdict %r in %s' % (verdict, row.get('id')))
    cls = CLASS_OF[verdict]
    if cls == 'contradiction':
        adj = row.get('adjudication') or {}
        result = str(adj.get('result') or adj.get('verdict') or '').strip().lower()
        cls = 'contradiction_resolved' if result and result not in UNRESOLVED else 'contradiction_open'
    return cls


def summarize(ledger):
    """Per-domain counts for the Atlas drill-down, or None when no ledger is declared."""
    if not ledger:
        return None
    if ledger.get('schema') != SCHEMA:
        raise ExternalEvidenceError('external ledger schema %r is not %s' % (ledger.get('schema'), SCHEMA))
    findings = ledger.get('findings') or []
    # A later adjudication row (same claim, id ending -ADJ or carrying adjudication)
    # resolves the contradiction it names; count each claim once, by its final state.
    by_domain = collections.OrderedDict()
    by_repo = collections.OrderedDict()
    for row in findings:
        cls = classify(row)
        dom = row.get('subsystem') or 'unclassified'
        d = by_domain.setdefault(dom, {'domain': dom, 'area': AREA_OF.get(dom), 'counts': collections.Counter(),
                                       'examples': collections.defaultdict(list)})
        d['counts'][cls] += 1
        if len(d['examples'][cls]) < 3:
            d['examples'][cls].append({'id': row.get('id'), 'title': row.get('title'), 'repo': row.get('repo')})
        r = by_repo.setdefault(row.get('repo'), collections.Counter())
        r[cls] += 1
    domains = []
    for dom in sorted(by_domain, key=lambda k: (-sum(by_domain[k]['counts'].values()), k)):
        d = by_domain[dom]
        domains.append({'domain': dom, 'area': d['area'],
                        'counts': {c: d['counts'].get(c, 0) for c in CLASSES},
                        'examples': {c: v for c, v in d['examples'].items()}})
    totals = collections.Counter()
    for d in domains:
        totals.update(d['counts'])
    return {
        'schema': SCHEMA,
        'evidence_classes': list(EVIDENCE_CLASSES),
        'notice': ('External recompilations are witnesses, not authority. These counts classify ledger findings; '
                   'a finding moves an ordinary cell only through its owning codec, frontier, correlation cell or certificate. '
                   'RECOMP_RUNTIME never certifies a runtime context.'),
        'sources': [{'id': s.get('id'), 'commit': s.get('commit'), 'license': s.get('license_spdx'),
                     'reuse': s.get('reuse')} for s in ledger.get('pinned_sources') or []],
        'classes': list(CLASSES),
        'class_labels': dict(CLASS_LABEL),
        'domains': domains,
        'by_repo': {k: {c: v.get(c, 0) for c in CLASSES} for k, v in by_repo.items()},
        'totals': {c: totals.get(c, 0) for c in CLASSES},
        'findings': len(findings),
    }
