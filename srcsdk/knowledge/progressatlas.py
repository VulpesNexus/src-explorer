"""Generated progress over registered populations, with three independent axes.

Source registries own claims. This module never upgrades a parser, layout,
confidence label, or historical certificate into current game acceptance.
"""
from __future__ import annotations
import collections
import datetime
import hashlib
import json
import re
from pathlib import Path

STAGES = ('identify', 'parse', 'inspect', 'visualize', 'export', 'import',
          'zero_edit_rebuild', 'fixed_edit', 'structural_edit', 'author',
          'package_apply', 'runtime_verified')
KNOWLEDGE = ('UNSEEN', 'IDENTIFIED', 'STRUCTURED', 'SEMANTIC',
             'CONSUMER_PROVEN', 'VERIFIED')
POSITIVE = {'PROVEN', 'CONTRACT_PROVEN', 'REGISTERED', 'SCOPED_PROOF', 'CERTIFIED'}
NOTICE = ('Counts describe registered, explicitly scoped populations, not all '
          'engine knowledge. Discovery can expand the denominator and reduce '
          'coverage without causing a regression. No overall reverse-engineering '
          'percentage is calculated.')
HERE = Path(__file__).resolve().parent
SOFTWARE = HERE.parents[1]
DEFAULT_DECLARATIONS = HERE / 'progress_declarations.json'
FAMILY_LABELS = {'vehicle':'Vehicles', 'world':'Tracks / worlds',
 'track-logic':'AI / lanes / cameras', 'collision':'Collision / physics',
 'traffic':'Traffic', 'texture':'Textures / images', 'audio':'Audio / music',
 'parameters':'Gameplay / configuration', 'frontend':'Frontend / UI / saves',
 'container':'Disc / packaging', 'executable':'Executables / debug evidence',
 'authoring':'Developer authoring evidence', 'video':'Video',
 'foreign':'Foreign carried content', 'ds-port':'Nintendo DS port',
 'unclassified':'Unclassified observed content', 'tooling':'Tooling / runtime'}

class AtlasError(ValueError):
    pass

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':')) + '\n'

def _title(value):
    return {'Burnout 1':'Burnout', 'Burnout 2: Point of Impact':'Burnout 2',
            'Burnout 3: Takedown':'Burnout 3'}.get(value, value)

def _platform(value):
    return {'ps2':'PS2', 'xbox':'Xbox', 'gc':'GameCube', 'gcn':'GameCube',
            'psp':'PSP', 'x360':'Xbox 360', 'xbox360':'Xbox 360',
            'ds':'Nintendo DS', 'nds':'Nintendo DS', 'pc':'PC'}.get(value, value)

def _unknown_stages():
    return {s:{'state':'NOT_MEASURED', 'evidence_ids':[]} for s in STAGES}

def _unit(ident, kind, label, family, domain, titles=(), platforms=(),
          knowledge='UNSEEN', evidence=(), owners=(), verified=None, scope=''):
    return {'id':ident, 'unit_kind':kind, 'label':label, 'asset_family':family,
            'domain':domain, 'titles':sorted(set(_title(t) for t in titles)),
            'platforms':sorted(set(_platform(p) for p in platforms)),
            'build_scope':[], 'scope':scope, 'knowledge':{'state':knowledge},
            'capabilities':_unknown_stages(),
            'portability':{'state':'NO_RELATIONSHIP_KNOWN', 'relations':[]},
            'evidence_ids':sorted(set(evidence)), 'certificate_ids':[],
            'last_verified':verified, 'first_bad_boundary':None,
            'blocker':None, 'todo_refs':[], 'question_refs':[],
            'source_owners':list(owners)}

def _set(unit, stage, state, evidence):
    unit['capabilities'][stage] = {'state':state,
                                 'evidence_ids':list(evidence)}

def repository_documentation(software=None, docs=None):
    """The `Reversing/` tree to fall back on for a file this checkout lacks.

    **58 of the Atlas's 96 Documentation inputs are not in git.** Measured
    2026-10-24 (`acquire` run against the main checkout's Documentation, then
    each source tested for presence in the redesign worktree and with
    `git ls-files`): `corpus_registry.json`, `TODO.md`, `OPEN_QUESTIONS.md`,
    `PRODUCT_CAPABILITY_GAPS.json`, a MOAS fence record and 53 sprint
    receipts under `vehicle-correlation/`, `frontier-expansion/`,
    `frontier-closure/` and `external-recomp/` are untracked files of the
    main checkout (56 ignored by `Reversing/Documentation/.gitignore`'s `/*`
    rule; `TODO.md` and `OPEN_QUESTIONS.md` are re-included by its `!/*.md`
    and were never committed), and the 19 hashed representatives live under
    `Reversing/Source Files`, which no worktree holds. So a git worktree read
    none of them and `rcbuild.build` refused every release there with
    *"missing source owner: corpus_registry.json"* (four `test_rcpackage`
    tests) while the main checkout passed. The same cause as
    `certproves.reconciliation_path` (2026-10-23), and the same owner: the
    repository `core.title.repo_root` finds -- the main checkout from a
    worktree inside its `.workspace/`; in the main checkout the two trees are
    one.

    Answers the repository's `Reversing/` only for this package's own
    checkout with the default Documentation: a caller-supplied `software` or
    `docs` (a planted tree) is never redirected, and `None` comes back in a
    release or when the repository is this checkout. Read-only: the fallback
    is only ever opened for reading and hashing.
    """
    if docs is not None:
        return None
    software = Path(software or SOFTWARE)
    if software.resolve() != SOFTWARE.resolve():
        return None
    try:
        from srcsdk.core import title                       # noqa: PLC0415
        repository = Path(title.repo_root())/'Reversing'
    except Exception:                                       # noqa: BLE001
        return None
    if repository.resolve() == (software.parent/'Reversing').resolve():
        return None
    return repository

def acquire(software=None, docs=None, declarations=None):
    """Read canonical sources only; never walk game media or masterdisc.

    Metadata censuses retain their original measurement dates. No historical
    result is silently rebound to this checkout's source or executable.

    A Documentation file (or a representative under `Source Files`) missing
    from this checkout is read from `repository_documentation()`'s tree when
    it holds it; it keeps its `Documentation/` key, because the key names the
    document, not the checkout. SUPERSEDED 2026-10-24, kept verbatim:
    ``path = base/relative`` and ``corpus_root = docs.parent/'Source
    Files'``, this checkout only.
    """
    from srcsdk.core import formatregistry, productcap, certgraph
    from srcsdk.tools import codecdirectory
    from srcsdk.knowledge import vehiclecorrelation, lineagegraph
    fallback = repository_documentation(software, docs)
    software = Path(software or SOFTWARE)
    docs = Path(docs or software.parent/'Reversing'/'Documentation')
    def locate(base, relative):
        own = base/relative
        if own.is_file() or fallback is None or base == software:
            return own
        there = fallback/base.relative_to(docs.parent)/relative
        return there if there.is_file() else own
    decl_path = Path(declarations or software/'srcsdk/knowledge/progress_declarations.json')
    declarations = json.loads(decl_path.read_text(encoding='utf-8'))
    sources = {}
    def read(relative, base=docs):
        path = locate(base, relative)
        if not path.is_file():
            raise AtlasError('missing source owner: ' + str(relative))
        key = ('Software/' if base == software else 'Documentation/') + relative
        sources[key] = {'path':key, 'sha256':digest(path)}
        return path
    def doc(relative):
        return json.loads(read(relative).read_text(encoding='utf-8'))
    for relative in ('srcsdk/core/formatregistry.py', 'srcsdk/core/ignorance.py',
                     'srcsdk/tools/codecdirectory.py', 'srcsdk/codecs/base.py',
                     'srcsdk/core/productcap.py', 'srcsdk/core/certgraph.py',
                     'srcsdk/knowledge/vehiclecorrelation.py',
                     'srcsdk/knowledge/vehicle_correlation.json',
                     'srcsdk/knowledge/CLASSIC_BURNOUT_LINEAGE.json',
                     'srcsdk/tools/assetexport.py', 'srcsdk/tools/blendercap.py',
                     'srcsdk/blender/scenebuild.py', 'srcsdk/blender/sceneread.py',
                     'srcsdk/knowledge/progress_template.html',
                     'srcsdk/progress/PROGRESS_MODEL.md',
                     'srcsdk/progress/PROGRESS_COUNTING_RULES.md'):
        read(relative, software)
    for codec in codecdirectory.codec_rows():
        # The register's package imports are also an input: removing a codec
        # from registration must stale the map even if its file still exists.
        path = software/'srcsdk/codecs'/(codec.name.replace('-', '_')+'.py')
        if path.is_file(): read(str(path.relative_to(software)).replace('\\','/'), software)
    read('srcsdk/codecs/__init__.py', software)
    # The source implementation fence covers adapters and return plumbing,
    # not just the small files that own the representative capability gates.
    for package in ('srcsdk','srcexplorer','semantics','retail'):
        for path in sorted((software/package).rglob('*.py')):
            if any(part in ('tests','fixtures','experiments','__pycache__','.git')
                   for part in path.relative_to(software).parts): continue
            read(path.relative_to(software).as_posix(), software)
    sources['Software/srcsdk/knowledge/progress_declarations.json'] = {
        'path':'Software/srcsdk/knowledge/progress_declarations.json',
        'sha256':digest(decl_path)}
    source_files = sorted((software/'srcsdk/codecs').glob('*.py'))
    # Native adapters are not necessarily registered codecs, but changing one
    # changes operation evidence and is a freshness input.
    for path in source_files:
        read(str(path.relative_to(software)).replace('\\','/'), software)
    contracts = [c.as_dict() for c in productcap.registry()]
    problems = productcap.check_registry()
    if problems: raise AtlasError('; '.join(problems))
    correlation = vehiclecorrelation.load(software/'srcsdk/knowledge/vehicle_correlation.json')
    problems = vehiclecorrelation.validate(correlation)
    if problems: raise AtlasError('; '.join(problems))
    graph_path = read('srcsdk/knowledge/CLASSIC_BURNOUT_LINEAGE.json', software)
    lineagegraph.LineageGraph.load(graph_path)  # Schema/edge validity gate.
    graph = json.loads(graph_path.read_text(encoding='utf-8'))
    corpus = doc('corpus_registry.json')
    census = json.loads(read('srcsdk/knowledge/content_census.json', software).read_text(encoding='utf-8'))
    operations = doc(declarations['operation_receipt'])
    # Replay the hashed representatives against current operation gates. These
    # are small bounded reads, not a traversal or a population certificate.
    from srcsdk.tools import assetexport, blendercap
    corpus_root = docs.parent/'Source Files'
    for row in operations['rows']:
        target = locate(corpus_root, row['path'])
        if not target.is_file():
            raise AtlasError('missing representative input: '+row['profile'])
        if digest(target) != row['sha256']:
            raise AtlasError('representative source hash drift: '+row['profile'])
        try:
            projection = assetexport.verdict(str(target))
            export = blendercap.export_capability(str(target))
            returned = blendercap.return_capability(str(target))
            row.update(project=projection.ok, blender_export=export.ok,
                       blender_return=returned.ok, export_reason=export.reason,
                       return_reason=returned.reason)
        except Exception as exc:
            raise AtlasError('operation replay failed: '+row['profile']+
                             ' ('+type(exc).__name__+')') from exc
    populations = {key:doc(value) for key,value in declarations['population_receipts'].items()}
    # External-recompilation evidence (2026-10-11): an optional drill-down
    # layer. Declared by path so its hash is a freshness input; never a measure.
    external = doc(declarations['external_evidence']) if declarations.get('external_evidence') else None
    certificates = certgraph.read_all(str(docs/'certificates'))
    certgraph.order(certificates)
    for cert in certificates.values(): read('certificates/'+cert.source)
    for frontier in (declarations['frontiers'] + declarations.get('manual_units', [])
                     + _cell_assertions(declarations)):
        if not frontier.get('owner') or not frontier.get('scope') or not frontier.get('last_verified'):
            raise AtlasError('manual declaration lacks owner/scope/date: '+str(frontier.get('id')))
        try: datetime.date.fromisoformat(frontier['last_verified'])
        except ValueError as exc: raise AtlasError('invalid manual date: '+frontier['id']) from exc
        if not frontier.get('evidence'): raise AtlasError('manual declaration lacks evidence: '+frontier['id'])
        for evidence in frontier['evidence']:
            path = read(evidence['path'])
            if digest(path) != evidence.get('sha256'):
                raise AtlasError('stale manual evidence: '+frontier['id']+' -> '+evidence['path'])
    for path in ('TODO.md', 'OPEN_QUESTIONS.md', 'SRC_KNOWN_LIMITATIONS.md',
                 'PRODUCT_CAPABILITY_GAPS.json'):
        read(path)
    for cells in correlation['cells'].values():
        for cell in cells.values():
            for witness in cell['evidence']:
                if witness.startswith(('https://', 'http://')):
                    sources['External/'+witness]={'path':witness, 'sha256':None, 'verification':'LINK_ONLY'}
                else:
                    read(witness, software if witness.startswith(('srcsdk/', 'srcexplorer/', 'emulab/')) else docs)
    # Certs are historical propositions. Match declared artifact hashes when
    # the target exists; an unmatched hash is never a current certificate.
    cert_rows = []
    for cert in certificates.values():
        row = cert.to_dict()
        binding = []
        for relative, expected in cert.artifacts.items():
            target = locate(docs, relative)
            if target.is_file():
                actual = digest(read(relative))
                binding.append('MATCH' if actual.startswith(str(expected)) else 'STALE')
            else: binding.append('UNAVAILABLE')
        row['artifact_binding'] = ('STALE' if 'STALE' in binding else
                                   'UNAVAILABLE' if 'UNAVAILABLE' in binding else 'MATCH')
        row['source_owner']='Documentation/certificates/'+cert.source
        # A cold-boot acceptance certificate names the vehicle context it
        # certifies. certgraph ignores the extra field; the Atlas reads it raw.
        raw=json.loads(locate(docs, 'certificates/'+cert.source).read_text(encoding='utf-8'))
        if raw.get('runtime_context'): row['runtime_context']=raw['runtime_context']
        cert_rows.append(row)
    from srcsdk.model import maturity as maturity_model
    maturity=[{'kind':row.kind.id,'label':row.kind.label,'dimensions':{
                 d:{'state':row.score(d).state,'value':row.score(d).value,'of':row.score(d).of,
                    'basis':row.score(d).basis,'note':row.score(d).note}
                 for d in maturity_model.DIMENSIONS}} for row in maturity_model.matrix()]
    for key, item in sources.items():
        if key.startswith('External/'): continue
        prefix, relative=key.split('/',1)
        target=locate(software if prefix=='Software' else docs, relative)
        if key=='Software/srcsdk/knowledge/progress_declarations.json': target=decl_path
        if digest(target)!=item['sha256']:
            raise AtlasError('source changed during progress acquisition: '+key)
    return {'schema':1, 'sources':sources, 'declarations':declarations,
            'formats':[r._asdict() for r in formatregistry.all_records()],
            'codecs':[r._asdict() for r in codecdirectory.codec_rows()],
            'contracts':contracts, 'correlation':correlation, 'lineage':graph,
            'corpus':corpus, 'content_census':census, 'operations':operations,
            'populations':populations, 'certificates':cert_rows, 'maturity':maturity,
            'external':external}

def _cell_assertions(declarations):
    """Contract assertions that also state a cell the contract has no stage for.

    The Product Capability Contract has one ``edit`` stage, so the map's
    ``structural_edit`` and ``author`` cells had no source and read
    NOT_MEASURED on every contract (measured 2026-12-13: 16 of 16), including
    routes whose topology edits the contract's own prose calls proven. An
    assertion that names ``atlas_stage`` fills that one cell from a dated,
    hash-pinned document, and only while the contract stage it leans on
    still has the state the assertion says. It is held to the rules of a
    manual declaration: owner, scope, date, pinned evidence."""
    return [a for a in declarations.get('contract_assertions', []) if a.get('atlas_stage')]

def as_of(declarations):
    """The newest dated verification the map carries.

    Until 2026-12-13 this was the file's one ``last_verified`` line, which
    nothing obliged anyone to move: the map was re-rendered from current
    sources for two months under "As of 2026-10-11". A date that is derived
    cannot be forgotten. It says when the newest declaration was verified,
    not that every declaration was verified then; each unit keeps its own."""
    rows = (declarations['frontiers'] + declarations.get('manual_units', [])
            + _cell_assertions(declarations))
    return max([declarations['last_verified']] + [r['last_verified'] for r in rows])

def build(inputs):
    """Pure compilation, independently testable with planted discriminators."""
    from srcsdk.core import corpus  # the one owner of which titles the corpus covers
    evidence = dict(inputs['sources'])
    for row in (inputs['declarations']['frontiers'] + inputs['declarations'].get('manual_units', [])
                + _cell_assertions(inputs['declarations'])):
        if not row.get('owner') or not row.get('scope') or not row.get('last_verified'):
            raise AtlasError('manual declaration lacks owner/scope/date')
        for witness in row.get('evidence', []):
            key = 'Documentation/'+witness['path']
            if key not in evidence or evidence[key]['sha256'] != witness.get('sha256'):
                raise AtlasError('stale manual evidence: '+row['id'])
    units = []
    formats = {r['key']:r for r in inputs['formats']}
    def evidence_id(path):
        if path.startswith(('https://', 'http://')): return 'External/'+path
        return ('Software/' if path.startswith(('srcsdk/', 'srcexplorer/', 'emulab/')) else 'Documentation/')+path
    def add(unit):
        if not unit['source_owners'] or not unit['evidence_ids']:
            raise AtlasError('unit lacks evidence owner: '+unit['id'])
        units.append(unit)
    for row in inputs['formats']:
        status = row['status']
        state = {'unknown':'IDENTIFIED', 'suspected':'IDENTIFIED',
                 'recognised':'IDENTIFIED', 'partial':'STRUCTURED',
                 'mostly':'STRUCTURED', 'known':'STRUCTURED',
                 'unclassifiable':'IDENTIFIED'}[status]
        owner = 'Software/srcsdk/core/formatregistry.py'
        unit = _unit('format/'+(row['key'] or 'extensionless'), 'format', row['label'],
                     row['family'], row['key'] or 'extensionless', row['titles'],
                     row['platforms'], state, [owner], [owner],
                     scope='Registry-declared title/platform sets; their Cartesian product is not asserted')
        unit['knowledge'].update(source_status=status, vocabulary_owner='core.ignorance.Status')
        unit['blocker'] = {'type':row['blocker'], 'owner':owner}
        unit['portability']['relations'] = [{'kind':lk[0], 'target':lk[1]} for lk in row['links']]
        if row['links']: unit['portability']['state']='SEMANTIC_RELATIONSHIP'
        unit['question_refs'] = ['formatregistry:'+row['key']+':'+str(i)
                                 for i,h in enumerate(row['hypotheses']) if h[1]=='open']
        add(unit)
    for row in inputs['codecs']:
        family_counts = collections.Counter(formats[e]['family'] for e in row['exts'] if e in formats)
        family = family_counts.most_common(1)[0][0] if family_counts else 'tooling'
        owner = 'Software/srcsdk/tools/codecdirectory.py'
        unit = _unit('codec/'+row['name'], 'codec', row['title'] or row['name'],
                     family, row['name'], platforms=[row['platform']],
                     knowledge='STRUCTURED', evidence=[owner], owners=[owner],
                     scope=row['writer_scope'] or 'Registered codec; per-file layout and product gates remain separate')
        unit['extensions'] = row['exts']
        for stage in ('parse', 'inspect'): _set(unit, stage, 'REGISTERED', [owner])
        if row['exts']: _set(unit, 'identify', 'REGISTERED', [owner])
        if 'W' in row['capabilities']: _set(unit, 'zero_edit_rebuild', 'REGISTERED', [owner])
        if row['round_trip_proven']: _set(unit, 'zero_edit_rebuild', 'SCOPED_PROOF', [owner])
        unit['knowledge']['proof_scope'] = row['writer_scope']
        add(unit)
    corpus_groups = {}
    for row in inputs['corpus']:
        if 'problem' in row: continue
        title, platform = _title(row.get('title','')), _platform(row.get('platform',''))
        if not corpus.in_scope(title): continue
        corpus_groups.setdefault((title,platform), []).append(row)
    for (title,platform), rows in sorted(corpus_groups.items()):
        owner = 'Documentation/corpus_registry.json'
        ident = 'corpus/'+title.lower().replace(' ','-')+'/'+platform.lower().replace(' ','-')
        unit = _unit(ident, 'corpus_context', title+' / '+platform, 'container',
                     'held-builds', [title], [platform], 'IDENTIFIED', [owner], [owner],
                     scope='Content anchors deduplicate counters; acquisition and build provenance retained')
        unit['build_scope'] = [{'id':r.get('canonical') or r.get('dir'),
                                'anchor':r.get('sha256') or None,
                                'build_type':r.get('build_type')} for r in rows]
        unit['population'] = {'build_rows':len(rows),
                              'unique_content_anchors':len({r['sha256'] for r in rows if r.get('sha256')}),
                              'unanchored_build_rows':sum(not r.get('sha256') for r in rows)}
        add(unit)
    correlation = inputs['correlation']
    for profile in correlation['profiles']:
        for domain in correlation['domains']:
            cell = correlation['cells'][profile['id']][domain['key']]
            owner = 'Software/srcsdk/knowledge/vehicle_correlation.json'
            ev = [evidence_id(x) for x in cell['evidence']] or [owner]
            state = cell.get('knowledge_state') or ('UNSEEN' if cell['confidence']=='UNKNOWN' else
                     'IDENTIFIED' if cell['confidence']=='INFERRED' else
                     'SEMANTIC' if cell['semantic_id'] else 'STRUCTURED')
            unit = _unit('vehicle-domain/'+profile['id']+'/'+domain['key'],
                         'vehicle_domain', domain['key'].replace('_',' '), 'vehicle',
                         domain['key'], [profile['title']], [profile['platform']],
                         state, ev, [owner], correlation.get('generated'), profile['vehicle_family'])
            unit['profile'] = profile['id']
            unit['build_scope'] = [{'versions':profile['versions'], 'generation':profile['generation']}]
            unit['knowledge'].update(confidence=cell['confidence'], representation=cell['representation'],
                                     semantic_id=cell['semantic_id'], layout_id=cell['layout_id'])
            unit['parser_owner'], unit['writer_owner'] = cell['parser'], cell['writer']
            unit['knowledge']['correction_of_prior_claim'] = bool(cell.get('superseded_claim') and cell['confidence']=='UNKNOWN')
            # A parser owning a domain is not proof of an operation on every
            # per-file layout. Correlation rows never enable product stages.
            add(unit)
    profiles = {p['id']:p for p in correlation['profiles']}
    for row in inputs['operations']['rows']:
        if row.get('error'): raise AtlasError('operation evidence failed: '+row['profile'])
        profile = profiles[row['profile']]
        owner = evidence_id(inputs['declarations']['operation_receipt'])
        unit = _unit('vehicle-context/'+row['profile'], 'vehicle_context',
                     profile['title']+' / '+profile['platform']+' / '+row['profile'],
                     'vehicle', 'geometry-journey', [profile['title']], [profile['platform']],
                     'STRUCTURED', [owner], [owner], inputs['declarations']['last_verified'],
                     'One source-hashed representative operation gate; population and runtime certificates are separate')
        unit['profile'] = row['profile']
        unit['build_scope'] = [{'source_path':row['path'], 'sha256':row['sha256'],
                                'versions':profile['versions']}]
        for stage in ('identify', 'parse', 'inspect'): _set(unit, stage, 'PROVEN', [owner])
        for stage,key in (('visualize','project'), ('export','blender_export'), ('fixed_edit','blender_return')):
            _set(unit, stage, 'PROVEN' if row[key] else 'REFUSED', [owner])
        unit['operation_reasons'] = {k:row[k] for k in ('export_reason','return_reason')}
        add(unit)
    contract_owner = 'Software/srcsdk/core/productcap.py'
    contracts = {row['id']:row for row in inputs['contracts']}
    for assertion in inputs['declarations'].get('contract_assertions', []):
        row = contracts.get(assertion['contract_id'])
        if not row or row['stages'][assertion['stage']]['state'] != assertion['state']:
            raise AtlasError('Product Capability Contract contradicts manual status: '+assertion['contract_id'])
        if not assertion.get('owner') or not assertion.get('evidence'):
            raise AtlasError('contract assertion lacks evidence owner')
    stage_map = {'identify':'identify', 'open':'inspect', 'export':'export',
                 'blender_import':'import', 'edit':'fixed_edit',
                 'write':'zero_edit_rebuild', 'runtime':'runtime_verified'}
    for row in inputs['contracts']:
        scope = row['scope']
        family = 'vehicle' if any('car' in k or 'vehicle' in k for k in scope['asset_kinds']) else 'world'
        unit = _unit('contract/'+row['id'], 'product_contract', row['label'], family,
                     'product-journey', [scope['title']] if scope['title'] else [],
                     scope['platforms'], 'STRUCTURED', [contract_owner], [contract_owner],
                     scope='Contract claim; runtime stages reference prior scoped journeys, not this checkout')
        unit['build_scope'] = [scope]
        unit['contract'] = row
        unit['certificate_ids'] = row['journeys']
        for source, target in stage_map.items():
            state = row['stages'][source]['state']
            _set(unit, target, 'CONTRACT_PROVEN' if state=='PROVEN' else state, [contract_owner])
        package = [row['stages'][s]['state'] for s in ('package','apply','read_back')]
        _set(unit, 'package_apply', 'CONTRACT_PROVEN' if all(s=='PROVEN' for s in package)
             else 'REFUSED' if 'REFUSED' in package else 'NOT_MEASURED', [contract_owner])
        for assertion in _cell_assertions(inputs['declarations']):
            if assertion['contract_id'] != row['id']: continue
            if assertion['atlas_stage'] not in STAGES or assertion['atlas_stage'] in stage_map.values():
                raise AtlasError('contract assertion names a cell the contract already owns: '+row['id'])
            if assertion.get('atlas_state') != 'SCOPED_PROOF':
                raise AtlasError('contract assertion may state SCOPED_PROOF only: '+row['id'])
            _set(unit, assertion['atlas_stage'], 'SCOPED_PROOF',
                 [evidence_id(e['path']) for e in assertion['evidence']])
            unit['evidence_ids'] = sorted(set(unit['evidence_ids'])
                                          | {evidence_id(e['path']) for e in assertion['evidence']})
            unit.setdefault('cell_scopes', {})[assertion['atlas_stage']] = {
                'scope':assertion['scope'], 'last_verified':assertion['last_verified']}
        unit['first_bad_boundary'] = row['missing'][0] if row['missing'] else None
        unit['blocker'] = {'type':row['release_class'], 'missing_stages':row['missing']}
        add(unit)
    for row in inputs['certificates']:
        owner = row.get('source_owner') or 'Documentation/certificates/'+row['certificate_id']+'.json'
        # The source file may use '__' rather than '/'; keep actual owner from
        # acquisition rather than constructing a fictitious certificate link.
        candidates = [key for key in evidence if key.startswith('Documentation/certificates/')
                      and key.endswith(row['certificate_id'].replace('/','__')+'.json')]
        if candidates: owner = candidates[0]
        else: owner = 'Software/srcsdk/core/certgraph.py'
        unit = _unit('certificate/'+row['certificate_id'], 'certificate', row['proposition'],
                     'tooling', 'certification', knowledge='STRUCTURED', evidence=[owner],
                     owners=[owner], verified=row.get('measured') or None, scope=row['scope'])
        unit['certificate_ids']=[row['certificate_id']]
        unit['certificate']={k:row[k] for k in ('result','artifact_binding','limitations','dependencies')}
        add(unit)
    # A certificate whose runtime_context names witness 'external_recompilation' was run
    # inside an independent recompilation of the executable (RECOMP_RUNTIME, 2026-10-11).
    # It is evidence about the recompiled program, never original-runtime acceptance:
    # it stays out of runtime_verified and out of both console runtime measures.
    def _recomp(r): return (r.get('runtime_context') or {}).get('witness')=='external_recompilation'
    recomp_certs=[r for r in inputs['certificates'] if r.get('runtime_context') and _recomp(r)]
    runtime_certs=[r for r in inputs['certificates'] if r.get('runtime_context') and not _recomp(r)]
    contexts_by_profile={u['profile']:u for u in units if u['unit_kind']=='vehicle_context'}
    for row in runtime_certs:
        ctx=row['runtime_context']
        unit=contexts_by_profile.get(ctx.get('profile'))
        if unit is None:
            raise AtlasError('runtime certificate names no held vehicle context: '+row['certificate_id'])
        if not ctx.get('cold_boot'):
            raise AtlasError('runtime certificate is not a cold-boot acceptance: '+row['certificate_id'])
        owner=row.get('source_owner')
        if owner not in evidence: raise AtlasError('missing evidence owner: '+str(owner))
        # A PASS scoped to part of the lifecycle (e.g. front end only) is evidence,
        # not acceptance: PARTIAL_RUNTIME is shown and never counted as proven.
        scoped=ctx.get('scope') not in (None,'','full','full_lifecycle')
        state=('PARTIAL_RUNTIME' if scoped else 'CERTIFIED') if row['result']=='PASS' else 'FAILED' if row['result']=='FAIL' else 'NOT_MEASURED'
        rank={'CERTIFIED':3,'PARTIAL_RUNTIME':2,'FAILED':1,'NOT_MEASURED':0}
        if rank.get(state,0)>rank.get(unit['capabilities']['runtime_verified']['state'],0):
            _set(unit,'runtime_verified',state,[owner])
        unit['certificate_ids']=sorted(set(unit['certificate_ids'])|{row['certificate_id']})
        # Only a certificate that certifies may be credited as a runtime gain; a FAIL or a
        # scoped pass stays attached to the context as evidence.
        if state=='CERTIFIED':
            unit['runtime_certificate_ids']=sorted(set(unit.get('runtime_certificate_ids',[]))|{row['certificate_id']})
        unit['evidence_ids']=sorted(set(unit['evidence_ids'])|{owner})
    for row in recomp_certs:
        ctx=row['runtime_context']
        unit=contexts_by_profile.get(ctx.get('profile'))
        if unit is None:
            raise AtlasError('recompilation witness names no held vehicle context: '+row['certificate_id'])
        owner=row.get('source_owner')
        if owner not in evidence: raise AtlasError('missing evidence owner: '+str(owner))
        unit.setdefault('recomp_runtime',[]).append({'certificate_id':row['certificate_id'],'result':row['result'],
            'scope':ctx.get('scope'),'artifact_binding':row.get('artifact_binding')})
        unit['certificate_ids']=sorted(set(unit['certificate_ids'])|{row['certificate_id']})
        unit['evidence_ids']=sorted(set(unit['evidence_ids'])|{owner})
    for row in inputs['declarations']['frontiers']:
        ev = [evidence_id(e['path']) for e in row['evidence']]
        unit = _unit('frontier/'+row['id'], 'frontier', row['blocker'], row['asset_family'],
                     row['domain'], [row['title']], [row['platform']], 'STRUCTURED', ev,
                     [evidence_id(row['owner'])], row['last_verified'], row['scope'])
        unit['frontier'] = row
        unit['first_bad_boundary'] = None if row['closed'] else row['first_bad_boundary']
        unit['blocker']={'type':row['blocker_type'], 'reason':row['blocker']}
        unit['todo_refs'], unit['question_refs'] = row['todo_refs'], row['question_refs']
        add(unit)
    for row in inputs['declarations'].get('manual_units', []):
        unit = dict(row['unit'])
        unit['evidence_ids'] = [evidence_id(e['path']) for e in row['evidence']]
        unit['source_owners'] = [evidence_id(row['owner'])]
        unit['last_verified'] = row['last_verified']
        add(unit)
    ids=[u['id'] for u in units]
    if len(ids)!=len(set(ids)): raise AtlasError('duplicate progress unit IDs')
    for unit in units:
        if unit['knowledge']['state'] not in KNOWLEDGE: raise AtlasError('unknown knowledge state: '+unit['id'])
        for ev in unit['evidence_ids'] + unit['source_owners']:
            if ev not in evidence: raise AtlasError('missing evidence owner: '+ev)
    operations=[u for u in units if u['unit_kind']=='vehicle_context']
    contexts={(u['titles'][0],u['platforms'][0]) for u in operations}
    geometry={(u['titles'][0],u['platforms'][0]) for u in operations if u['capabilities']['visualize']['state']=='PROVEN'}
    edits={(u['titles'][0],u['platforms'][0]) for u in operations if u['capabilities']['fixed_edit']['state']=='PROVEN'}
    bgv=inputs['populations']['bgv_zero']
    pcf=inputs['populations']['pcf_zero']
    bgv_identity=sum(r.get('byte_exact') is True and r.get('record_roundtrip') is True for r in bgv['rows'])
    if bgv_identity!=bgv['passed'] or len(bgv['rows'])!=bgv['files']: raise AtlasError('BGV zero-edit denominator mismatch')
    pcf_identity=sum(r.get('identity',r.get('identityByteExact')) is True for r in pcf)
    if pcf_identity!=len(pcf): raise AtlasError('PCF identity population has failures')
    extra_identity=extra_population=0
    psp=inputs['populations'].get('psp_zero')
    if psp:
        if not psp['fence_equal'] or psp['failures'] or psp['passed']!=psp['files']:
            raise AtlasError('PSP identity population is not certified')
        # A receipt fenced on an earlier encoder certifies that encoder, not the current one.
        for owner,value in (psp.get('fence_after') or {}).items():
            if inputs['sources'].get('Software/'+owner,{}).get('sha256')!=value:
                raise AtlasError('PSP identity population encoder changed: '+owner)
        extra_identity+=psp['passed'];extra_population+=psp['files']
    b1b2=inputs['populations']['b1b2']['populations']
    residue=b1b2['b2_xbox']['remaining_main']+b1b2['b2_gc']['remaining_geometry_failures']
    current=inputs['populations'].get('b1b2_current')
    if current:
        if not current['sourceFence']['b1Unchanged'] or not current['sourceFence']['b2XboxUnchanged']:
            raise AtlasError('B1/B2 closure population source fence failed')
        residue=current['b2Xbox']['unexplainedAfter']+b1b2['b2_gc']['remaining_geometry_failures']
    measures={
      'vehicle_geometry_contexts':{'value':len(geometry), 'denominator':len(contexts), 'scope':'Distinct held title/platform representative gates; bounded geometry, not complete materials or runtime'},
      'native_edit_contexts':{'value':len(edits), 'denominator':len(contexts), 'scope':'Distinct title/platform representative return gates; fixed fields, not fresh authoring'},
      'population_zero_edit_certificates':{'value':bgv_identity+pcf_identity+extra_identity, 'denominator':bgv['files']+len(pcf)+extra_population, 'scope':'Registered PS2 BGV, PS2/GC PCF'+(' and certified PSP file locations including documented regional/superseded copies' if psp else '')+'; attribute encoder coverage, not unique formats or game runtime'},
      'b2_unclassified_vehicle_objects':{'value':residue, 'denominator':b1b2['b2_xbox']['objects']+b1b2['b2_gc']['objects'], 'scope':'Declared Xbox/GC object census; classified zero-draw wheels retained'},
      'vehicle_known_domain_cells':{'value':sum(c['confidence']!='UNKNOWN' for p in correlation['cells'].values() for c in p.values()), 'denominator':len(correlation['profiles'])*len(correlation['domains']), 'scope':'Non-UNKNOWN correlation cells; inferred, measured and proven remain distinct'},
      'registered_codecs':{'value':len(inputs['codecs']), 'denominator':len(inputs['codecs']), 'scope':'Registered codec classes, not known on-disc extensions or per-file parse coverage'},
      'registered_codec_writers':{'value':sum('W' in r['capabilities'] for r in inputs['codecs']), 'denominator':len(inputs['codecs']), 'scope':'Registered class writer declarations; scoped exceptions and native adapters separate'},
      'declared_runtime_journeys':{'value':len({j for c in inputs['contracts'] if c['stages']['runtime']['state']=='PROVEN' for j in c['journeys']}), 'denominator':len({j for c in inputs['contracts'] for j in c['journeys']}), 'scope':'Historical Product Capability Contract journey IDs; no claim of current artifact certification'},
      'open_first_bad_boundaries':{'value':sum(not r['closed'] for r in inputs['declarations']['frontiers']), 'denominator':len(inputs['declarations']['frontiers']), 'scope':'Stable declared frontier units; closed rows remain in the denominator'},
    }
    from . import progresssummary
    zero_rows={k:(v.get('rows') if isinstance(v,dict) else v) for k,v in inputs['populations'].items()
               if (isinstance(v,dict) and isinstance(v.get('rows'),list)) or isinstance(v,list)}
    vctx=progresssummary.vehicle_contexts({'units':units}, zero_rows)
    editable=[c for c in vctx.values() if c['stages']['edit']]
    measures['runtime_certified_contexts']={'value':sum(c['stages']['runtime'] for c in editable),
        'denominator':len(editable),
        'scope':'Natively editable title/platform vehicle contexts with an edited asset cold-booted: historical Product Capability Contract journeys or current cold-boot acceptance certificates; never parser, preview, Blender or rebuild evidence'}
    full=lambda r: r['result']=='PASS' and r['runtime_context'].get('scope') in (None,'','full','full_lifecycle')
    measures['runtime_acceptance_certificates']={'value':sum(full(r) for r in runtime_certs),
        'denominator':len(runtime_certs),
        'scope':'Full-lifecycle cold-boot acceptance certificates naming a vehicle context (Documentation/certificates, runtime_context); scoped passes (front end only), FAIL and NOT MEASURED stay in the denominator'}
    if recomp_certs:
        measures['recomp_runtime_witnesses']={'value':sum(r['result']=='PASS' for r in recomp_certs),
            'denominator':len(recomp_certs),
            'scope':'Edited-asset runs inside an independent recompilation of the original executable (RECOMP_RUNTIME, runtime_context.witness external_recompilation); evidence about the recompiled program, never counted as runtime certification or original-console acceptance'}
    x360=inputs['populations'].get('x360_uv')
    if x360:
        fence=x360['code_fence']; source=inputs['populations']['x360_sources']
        count=x360['counts']['files']
        if (x360['fails'] or x360['counts']['uv_edit_files']!=count
            or not fence['producer_reported_unchanged']
            or fence['owners_before']!=fence['independently_verified_after']
            or source['changed_sources'] or len(source['sources'])!=count
            or source['files']!=count
            or x360['input_fence']['changed_sources']
            or source['source_manifest_sha256']!=x360['input_fence']['source_manifest_sha256']):
            raise AtlasError('X360 UV mutation population fence failed')
        for owner,digest in fence['owners_before'].items():
            if inputs['sources'].get('Software/'+owner,{}).get('sha256')!=digest:
                raise AtlasError('X360 UV mutation encoder changed: '+owner)
        measures['x360_native_uv_mutation_files']={
            'value':x360['counts']['uv_edit_files'],'denominator':count,
            'scope':'Recovered completed UV-only mutation result with independently verified source/code fences; output persistence failure retained. Guarded carry is excluded from zero-edit encoder counts; no game runtime.'}
        if 'position_edit_files' in x360['counts']:
            measures['x360_native_position_mutation_files']={
                'value':x360['counts']['position_edit_files'],'denominator':count,
                'scope':'One fixed-size position mutation per file inside each object’s original box and origin distance, independently read back under the same source/code fences as the UV population; no game runtime.'}
    gc=inputs['populations'].get('gc_native_edit')
    if gc:
        fence=gc['code_fence']
        if (gc['failures'] or not gc['source_fence']['all_unchanged'] or not fence['unchanged']
                or fence['before']!=fence['after'] or gc['gc_writable']!=gc['gc']):
            raise AtlasError('B1 GameCube native edit population fence failed')
        for owner,value in fence['after'].items():
            if inputs['sources'].get('Software/'+owner,{}).get('sha256')!=value:
                raise AtlasError('B1 GameCube native edit encoder changed: '+owner)
        measures['b1_gc_native_edit_files']={'value':gc['gc_mutation_pass'],'denominator':gc['gc'],
            'scope':'Held B1 GameCube vehicle files whose body/LOD position and UV mutation writes into the native GX arrays and reads back independently; source and code fenced; no game runtime.'}
    if inputs['declarations'].get('metric_recipes'):
        raise AtlasError('manual numeric metrics are refused; add a reproducible selector')
    # Compile queryable domain denominators from the correlation owner. This
    # is a relationship axis, never an implicit capability promotion.
    from . import vehiclecorrelation
    pair_summaries=[]
    domain_units={u['id']:u for u in units if u['unit_kind']=='vehicle_domain'}
    for source in correlation['profiles']:
        for target in correlation['profiles']:
            if source['id']==target['id']: continue
            pair=vehiclecorrelation.pair(source['id'], target['id'], correlation)
            pair_summaries.append({'source':pair['source'],'target':pair['target'],
                'denominator':pair['denominator'],'relationships':pair['relationships'],
                'portability':pair['portability'],
                'domain_ids_by_relationship':{kind:[r['domain'] for r in pair['domains']
                    if r['relationship']==kind] for kind in pair['relationships']}})
            for row in pair['domains']:
                if row['relationship']=='UNKNOWN': continue
                unit=domain_units['vehicle-domain/'+source['id']+'/'+row['domain']]
                unit['portability']['relations'].append({'target':target['id'],
                    'relationship':row['relationship'],'action':row['portability']})
                states={'DIRECT_COPY':'DIRECTLY_REUSABLE','GEOMETRY_REENCODE':'TRANSLATED',
                    'REAUTHOR':'EXPLICIT_INCOMPATIBLE_BOUNDARY','REFUSE':'EXPLICIT_INCOMPATIBLE_BOUNDARY'}
                current=states.get(row['portability'],'SEMANTIC_RELATIONSHIP')
                previous=unit['portability']['state']
                if previous=='NO_RELATIONSHIP_KNOWN': unit['portability']['state']=current
                elif previous!=current: unit['portability']['state']='MIXED_SCOPED_RELATIONSHIPS'
    relationships=[{'id':e['id'], 'source':e['source'], 'target':e['target'],
                    'relation':e['relation'], 'status':e['status'],
                    'portability':e.get('portability',[]), 'evidence_ids':e.get('evidence',[])}
                   for e in inputs['lineage']['edges']]
    result={'schema':1, 'notice':NOTICE, 'as_of':as_of(inputs['declarations']),
            'axes':{'knowledge':list(KNOWLEDGE),'capability':list(STAGES),
                    'portability':'Canonical lineage relations and domain portability obligations; never automatic writer permission'},
            'families':{k:FAMILY_LABELS.get(k,k) for k in sorted({u['asset_family'] for u in units})},
            'units':sorted(units,key=lambda u:u['id']), 'metrics':measures,
            'evidence':evidence, 'lineage':relationships, 'lineage_nodes':inputs['lineage']['nodes'], 'vehicle_pairs':pair_summaries,
            'populations':{'content_census_files':inputs['content_census']['files'],
                           'content_census_measured':inputs['content_census']['generated'],
                           'format_registry':len(inputs['formats']),
                           'vehicle_domains':len(correlation['domains']),
                           'vehicle_families':len(correlation['profiles'])},
            'source_digest':hashlib.sha256(canonical_json(evidence).encode('utf-8')).hexdigest()}
    result['summary']=progresssummary.summarize(result, inputs.get('maturity', []), zero_rows)
    from srcsdk.knowledge import externalevidence
    external=externalevidence.summarize(inputs.get('external'))
    if external is not None: result['external']=external
    return result

def snapshot(data):
    return {'schema':1,'as_of':data['as_of'],'source_digest':data['source_digest'],
            'metrics':data['metrics'], 'units':{
              u['id']:{'kind':u['unit_kind'], 'knowledge':u['knowledge']['state'],
                       'stages':{s:v['state'] for s,v in u['capabilities'].items() if v['state']!='NOT_MEASURED'},
                       'first_bad_boundary':u['first_bad_boundary'],
                       'certificate_ids':u['certificate_ids'],
                       'runtime_certificate_ids':u.get('runtime_certificate_ids',[]),
                       'knowledge_correction':u['knowledge'].get('correction_of_prior_claim',False),
                       'portability':u['portability']['state'],
                       'portability_digest':hashlib.sha256(canonical_json(u['portability']).encode('utf-8')).hexdigest()}
              for u in data['units']}}

def compare(base, head):
    if isinstance(base.get('units'),list): base=snapshot(base)
    if isinstance(head.get('units'),list): head=snapshot(head)
    a,b=base['units'],head['units']
    changes={'newly_declared_cells':sorted(set(b)-set(a)),
             'removed_cells':sorted(set(a)-set(b)), 'advanced_cells':[],
             'regressed_cells':[], 'closed_first_bad_boundaries':[],
             'new_first_bad_boundaries':[], 'moved_first_bad_boundaries':[],
             'capabilities_gained':[], 'capabilities_lost':[],
             'runtime_certifications_gained':[], 'portability_changes':[], 'metric_changes':[],
             'knowledge_corrections':[]}
    for ident in sorted(set(a)&set(b)):
        old,new=a[ident],b[ident]
        advanced=KNOWLEDGE.index(new['knowledge'])>KNOWLEDGE.index(old['knowledge'])
        regressed=KNOWLEDGE.index(new['knowledge'])<KNOWLEDGE.index(old['knowledge'])
        for stage in STAGES:
            before,after=old['stages'].get(stage) in POSITIVE,new['stages'].get(stage) in POSITIVE
            if after and not before:
                changes['capabilities_gained'].append({'id':ident,'stage':stage});advanced=True
            if before and not after:
                changes['capabilities_lost'].append({'id':ident,'stage':stage});regressed=True
        if old.get('portability_digest')!=new.get('portability_digest'):
            changes['portability_changes'].append({'id':ident,'before':old['portability'],'after':new['portability']})
        if advanced: changes['advanced_cells'].append(ident)
        if regressed:
            changes['regressed_cells'].append(ident)
            if new.get('knowledge_correction'):
                changes['knowledge_corrections'].append(ident)
        before,after=old['first_bad_boundary'],new['first_bad_boundary']
        if before and not after: changes['closed_first_bad_boundaries'].append(ident)
        elif after and not before: changes['new_first_bad_boundaries'].append(ident)
        elif before!=after: changes['moved_first_bad_boundaries'].append({'id':ident,'before':before,'after':after})
        if new['stages'].get('runtime_verified') in POSITIVE and old['stages'].get('runtime_verified') not in POSITIVE:
            # Snapshots before 2026-10-08 carry no runtime_certificate_ids (their contexts were
            # certified only by historical journeys, which are certificate_ids).
            certifying=new.get('runtime_certificate_ids') or new['certificate_ids']
            changes['runtime_certifications_gained'].extend({'id':ident,'certificate_id':c}
                for c in certifying)
    for ident in sorted(set(b)-set(a)):
        if b[ident]['first_bad_boundary']:
            changes['new_first_bad_boundaries'].append(ident)
    for ident in sorted(set(a)-set(b)):
        changes['regressed_cells'].append(ident)
        changes['capabilities_lost'].extend({'id':ident,'stage':s} for s,v in a[ident]['stages'].items() if v in POSITIVE)
    for key in sorted(set(base['metrics'])|set(head['metrics'])):
        old,new=base['metrics'].get(key),head['metrics'].get(key)
        if old!=new:
            changes['metric_changes'].append({'metric':key,'before':old,'after':new,
                'classification':'EXPANDED_SCOPE' if new and (not old or new['denominator']>old['denominator']) else 'STATE_CHANGE'})
    changes['scope_classification']='EXPANDED_SCOPE' if changes['newly_declared_cells'] else 'UNCHANGED_SCOPE'
    changes['regression_present']=bool(changes['regressed_cells'])
    changes['capability_regression_present']=bool(changes['capabilities_lost'])
    return changes

def delta_markdown(delta, title='frontier sprint'):
    out=['# Progress delta — '+title,'',NOTICE,'',
         '| Metric | Before → after | Declared denominator and scope |','|---|---|---|']
    for row in delta['metric_changes']:
        a,b=row['before'],row['after']
        if not b: continue
        if not a:
            out.append('| '+row['metric']+' | undeclared → '+str(b['value'])+' | Newly registered denominator '+str(b['denominator'])+'; '+b['scope']+' |')
            continue
        out.append('| '+row['metric']+' | '+str(a['value'])+' → '+str(b['value'])+
                   ' | '+str(a['denominator'])+' → '+str(b['denominator'])+'; '+b['scope']+' |')
    out.extend(['','Expanded scope, knowledge corrections and executable capability losses are separate. Knowledge corrections retain the downgraded cells rather than erasing history.'])
    for key in ('newly_declared_cells','removed_cells','advanced_cells','regressed_cells',
                'closed_first_bad_boundaries','new_first_bad_boundaries',
                'moved_first_bad_boundaries','capabilities_gained','capabilities_lost',
                'runtime_certifications_gained','portability_changes','knowledge_corrections'):
        out.extend(['','## '+key.replace('_',' '),'', str(len(delta[key]))+' recorded changes.'])
        out.extend('- '+(r if isinstance(r,str) else json.dumps(r,ensure_ascii=False,sort_keys=True)) for r in delta[key])
    return '\n'.join(out)+'\n'
