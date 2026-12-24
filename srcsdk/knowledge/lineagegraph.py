"""Scoped evidence graph. Ancestry is never an implicit authoring permission.

Uses the SDK's existing grade/tier/witness vocabulary. No binary parsing, atlas
writes, network access, or writer dispatch occurs here. Accepted portability
requires an explicit, directional, domain-specific contract; graph reachability
alone is deliberately insufficient.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path

from srcsdk.core import provenance

NODE_TYPES = {'product', 'build', 'platform_branch', 'source_branch', 'subsystem',
              'format', 'toolchain', 'middleware'}
RELATIONS = set('USES_FORMAT BUILT_FROM BRANCHED_FROM PORT_OF CODE_DESCENDS_FROM ENGINE_DESCENDS_FROM GAMEPLAY_DESCENDS_FROM RENDERER_DESCENDS_FROM PLATFORM_LAYER_REWRITE FORMAT_SUCCESSOR FORMAT_VERSION_OF SCHEMA_DESCENDS_FROM DIRECT_CODE_IDENTITY HIGH_CONFIDENCE_CODE_CORRESPONDENCE SEMANTIC_SUCCESSOR SHARES_SOURCE_MODULE SHARES_ASSERTION SHARES_TYPE LAYOUT_EVOLVES_FROM TOOLCHAIN_SUCCESSOR MIDDLEWARE_SUCCESSOR FEATURE_INTRODUCED FEATURE_REMOVED FEATURE_REAUTHORED PROVEN_DIVERGENCE POSSIBLE_RELATIONSHIP RELATIONSHIP_REJECTED'.split())
STATUSES = {'ACCEPTED', 'CANDIDATE', 'SUPERSEDED', 'REJECTED'}
VERDICTS = set('DIRECTLY_PORTABLE BINARY_COMPATIBLE STRUCTURALLY_COMPATIBLE SEMANTIC_TRANSLATION_REQUIRED REAUTHOR_REQUIRED TARGET_HAS_NO_EQUIVALENT PROVEN_INCOMPATIBLE INSUFFICIENT_EVIDENCE'.split())
ANCESTRY = set('BRANCHED_FROM CODE_DESCENDS_FROM ENGINE_DESCENDS_FROM GAMEPLAY_DESCENDS_FROM RENDERER_DESCENDS_FROM FORMAT_SUCCESSOR SCHEMA_DESCENDS_FROM LAYOUT_EVOLVES_FROM TOOLCHAIN_SUCCESSOR MIDDLEWARE_SUCCESSOR SEMANTIC_SUCCESSOR'.split())
DOMAINS = {
    'track': ['track.static_world', 'track.streamed_world', 'track.pvs', 'track.materials', 'track.collision', 'track.lanes', 'track.traffic', 'track.cameras', 'track.audio', 'track.gameplay'],
    'vehicle': ['vehicle.geometry', 'vehicle.parts', 'vehicle.deformation', 'vehicle.physics', 'vehicle.audio', 'vehicle.textures', 'vehicle.tag_points'],
}
DEFAULT_GRAPH = Path(__file__).with_name('CLASSIC_BURNOUT_LINEAGE.json')

class GraphError(ValueError):
    """Invalid evidence, reference, or ambiguous selector; never a permission."""

def _unique(rows, what):
    out = {}
    for row in rows:
        key = row.get('id')
        if not isinstance(key, str) or not key or key in out:
            raise GraphError('duplicate or missing %s id: %r' % (what, key))
        out[key] = row
    return out

class LineageGraph:
    def __init__(self, document):
        self.document = deepcopy(document)
        if document.get('schema_version') != 1:
            raise GraphError('unsupported lineage schema')
        self.nodes = _unique(self.document['nodes'], 'node')
        self.evidence = _unique(self.document['evidence'], 'evidence')
        self.edges = _unique(self.document['edges'], 'edge')
        self.validate()

    @classmethod
    def load(cls, path=None):
        return cls(json.loads(Path(path or DEFAULT_GRAPH).read_text(encoding='utf-8')))

    def validate(self):
        for node in self.nodes.values():
            if node.get('type') not in NODE_TYPES or not node.get('label'):
                raise GraphError('invalid node ' + node['id'])
            if node.get('product') and node['product'] not in self.nodes:
                raise GraphError('unknown product')
        for item in self.evidence.values():
            if item.get('grade') not in provenance.GRADES or item.get('tier') not in provenance.TIERS:
                raise GraphError('invalid provenance ' + item['id'])
            if item.get('witness') not in provenance.WITNESSES or not item.get('method'):
                raise GraphError('missing evidence method/witness')
            if not item.get('locator') or not item.get('qualification'):
                raise GraphError('unqualified evidence')
            pin = item.get('sha256', '')
            if len(pin) != 64 or any(c not in '0123456789abcdef' for c in pin):
                raise GraphError('evidence needs exact SHA-256')
            # Delegate ceilings to the established SDK policy, not a parallel ladder.
            try:
                provenance.Claim(item['id'], item['qualification'], item['grade'],
                                 tier=item['tier'], witnesses=(item['witness'],))
            except ValueError as error:
                raise GraphError(str(error)) from error
        for edge in self.edges.values():
            if edge.get('source') not in self.nodes or edge.get('target') not in self.nodes:
                raise GraphError('dangling edge ' + edge['id'])
            if edge.get('relation') not in RELATIONS or edge.get('status') not in STATUSES:
                raise GraphError('invalid relationship/status')
            if edge.get('grade') not in provenance.GRADES:
                raise GraphError('invalid edge grade')
            if not edge.get('subsystem') or not edge.get('qualification') or not edge.get('evidence'):
                raise GraphError('unscoped or unsupported edge')
            if any(i not in self.evidence for i in edge['evidence'] + edge.get('counterevidence', [])):
                raise GraphError('dangling evidence')
            if provenance.rank(edge['grade']) < min(provenance.rank(self.evidence[i]['grade']) for i in edge['evidence']):
                raise GraphError('edge grade exceeds supporting evidence')
            if any(i not in self.edges or i == edge['id'] for i in edge.get('supersedes', [])):
                raise GraphError('invalid supersession')
            scope = edge.get('scope', {})
            if set(scope) != {'source_builds', 'target_builds', 'source_platforms', 'target_platforms', 'coverage'}:
                raise GraphError('scope must explicitly declare both endpoints and coverage')
            if scope['coverage'] not in {'EXACT_BUILDS', 'NAMED_POPULATION', 'TITLE_HYPOTHESIS'}:
                raise GraphError('unknown coverage')
            if any(i not in self.nodes or self.nodes[i]['type'] != 'build' for i in scope['source_builds'] + scope['target_builds']):
                raise GraphError('unknown scoped build')
            if scope['coverage'] == 'EXACT_BUILDS' and not (scope['source_builds'] and scope['target_builds']):
                raise GraphError('exact scope requires both build populations')
            for side in ('source', 'target'):
                endpoint = self.nodes[edge[side]]
                for key in scope[side+'_builds']:
                    build = self.nodes[key]
                    if endpoint['type'] == 'build' and key != endpoint['id']:
                        raise GraphError('exact endpoint and scoped build disagree')
                    if endpoint.get('product', endpoint['id']) != build.get('product'):
                        raise GraphError('scoped build belongs to another product')
                    if endpoint.get('platform') and endpoint['platform'] != build.get('platform'):
                        raise GraphError('scoped build belongs to another platform')
                    if build.get('platform') not in scope[side+'_platforms']:
                        raise GraphError('scoped build missing from platform scope')
            if edge['relation'] == 'USES_FORMAT' and edge.get('portability'):
                raise GraphError('format-use observations cannot authorize portability')
            for contract in edge.get('portability', []):
                if edge.get('concept') and contract.get('concept') != edge['concept']:
                    raise GraphError('contract must preserve the edge concept scope')
                if contract.get('verdict') not in VERDICTS or not contract.get('domain'):
                    raise GraphError('invalid portability contract')
                if contract.get('direction') not in {'forward', 'reverse'}:
                    raise GraphError('port direction must be explicit')
                if not all(contract.get(k) for k in ('why', 'qualification', 'next_discriminator')):
                    raise GraphError('unqualified portability contract')
                if contract.get('verdict') != 'INSUFFICIENT_EVIDENCE':
                    if not (scope['source_builds'] and scope['target_builds']):
                        raise GraphError('portability requires enumerated build populations')
                    if edge['status'] != 'ACCEPTED' or edge['grade'] not in {'OBS', 'SUP'}:
                        raise GraphError('speculative edge cannot authorize portability')
                    refs = contract.get('evidence', [])
                    if not refs or any(i not in edge['evidence'] for i in refs):
                        raise GraphError('contract needs its own evidence references')
                    if not any(self.evidence[i]['grade'] in {'OBS','SUP'} and self.evidence[i].get('reviewed') and contract['domain'] in self.evidence[i].get('domains', []) for i in refs):
                        raise GraphError('portability needs reviewed domain-specific evidence')
                    if scope['coverage'] == 'TITLE_HYPOTHESIS':
                        raise GraphError('title hypothesis cannot authorize portability')
                    if contract['verdict'] in {'PROVEN_INCOMPATIBLE', 'TARGET_HAS_NO_EQUIVALENT'} and not contract.get('mechanism'):
                        raise GraphError('a failed experiment is not an impossibility proof')
        # Supersession is an audit trail, never an implicit removal by timestamp.
        for edge in self.edges.values():
            for old in edge.get('supersedes', []):
                if self.edges[old]['status'] not in {'SUPERSEDED', 'REJECTED'}:
                    raise GraphError('superseded edge still current')

    def resolve(self, selector):
        if selector in self.nodes:
            return selector
        folded = selector.casefold()
        matches = [n['id'] for n in self.nodes.values() if folded in [s.casefold() for s in [n['label']] + n.get('aliases', [])]]
        if len(matches) != 1:
            raise GraphError('unknown or ambiguous selector: ' + selector)
        return matches[0]

    def _contains(self, selector, endpoint):
        if selector == endpoint:
            return True
        a, b = self.nodes[selector], self.nodes[endpoint]
        return ((a['type'] == 'product' and b.get('product') == selector)
                or (a['type'] == 'platform_branch' and b['type'] == 'build'
                    and a.get('product') == b.get('product')
                    and a.get('platform') == b.get('platform')))

    def relations(self, source=None, target=None, subsystem=None, platform=None,
                  relation=None, grade=None, historical=False):
        source = self.resolve(source) if source else None
        target = self.resolve(target) if target else None
        rows = []
        for edge in self.edges.values():
            if not historical and edge['status'] != 'ACCEPTED':
                continue
            if source and not self._contains(source, edge['source']):
                continue
            if target and not self._contains(target, edge['target']):
                continue
            if subsystem and edge['subsystem'] != subsystem:
                continue
            if relation and edge['relation'] != relation:
                continue
            if grade and edge['grade'] != grade:
                continue
            if platform and platform not in edge['scope']['source_platforms'] + edge['scope']['target_platforms']:
                continue
            rows.append(deepcopy(edge))
        return rows

    def explain(self, edge_id):
        edge = deepcopy(self.edges[edge_id])
        edge['evidence_records'] = [deepcopy(self.evidence[i]) for i in edge['evidence']]
        edge['counterevidence_records'] = [deepcopy(self.evidence[i]) for i in edge.get('counterevidence', [])]
        return edge

    def traverse(self, selector, direction='ancestors', subsystem=None, historical=False):
        start = self.resolve(selector)
        visited, pending, paths = {start}, [start], []
        while pending:
            current = pending.pop(0)
            for edge in self.relations(subsystem=subsystem, historical=historical):
                if edge['relation'] not in ANCESTRY:
                    continue
                near, far = (edge['target'], edge['source']) if direction == 'ancestors' else (edge['source'], edge['target'])
                if self._contains(current, near):
                    paths.append(edge)
                    if far not in visited:
                        visited.add(far)
                        pending.append(far)
        return {'start': start, 'direction': direction, 'nodes': sorted(visited - {start}),
                'edges': list({e['id']: e for e in paths}.values()),
                'qualification': 'Reachability describes lineage only; portability is not transitive.'}

    def _applicable(self, selector, endpoint, builds, platforms):
        if self._contains(selector, endpoint):
            return True
        node, end = self.nodes[selector], self.nodes[endpoint]
        if node['type'] != 'build':
            return False
        # Exact build claims never broaden to unmeasured builds on the same platform.
        if builds:
            return selector in builds
        return node.get('product') == end.get('product', endpoint) and node.get('platform') in platforms

    def portability(self, source, target, domain, concept=None):
        source, target = self.resolve(source), self.resolve(target)
        if domain in DOMAINS:
            return {'source': source, 'target': target, 'domain': domain,
                    'verdict': 'INSUFFICIENT_EVIDENCE', 'aggregate': True,
                    'qualification': 'Composite domains require separate decisions; no whole-domain permission.',
                    'domains': [self.portability(source, target, d, concept) for d in DOMAINS[domain]]}
        candidates, contextual = [], []
        for edge in self.edges.values():
            if edge['status'] != 'ACCEPTED':
                continue
            for contract in edge.get('portability', []):
                if contract['domain'] != domain:
                    continue
                required_concept = contract.get('concept')
                if concept and required_concept and concept != required_concept:
                    continue
                reverse = contract['direction'] == 'reverse'
                a, b = ('target', 'source') if reverse else ('source', 'target')
                scope = edge['scope']
                if self._applicable(source, edge[a], scope[a+'_builds'], scope[a+'_platforms']) and self._applicable(target, edge[b], scope[b+'_builds'], scope[b+'_platforms']):
                    item = dict(deepcopy(contract), edge=edge['id'], evidence=contract.get('evidence', []),
                                counterevidence=edge.get('counterevidence', []), scope=deepcopy(scope))
                    # A product query can show scoped results but cannot promote one sample
                    # into a verdict covering every platform/build of that product.
                    broad = (self.nodes[source]['type'] == 'product' or self.nodes[target]['type'] == 'product'
                             or (self.nodes[source]['type'] != 'build' and bool(scope[a+'_builds']))
                             or (self.nodes[target]['type'] != 'build' and bool(scope[b+'_builds'])))
                    broad = broad or bool(required_concept and not concept)
                    (contextual if broad else candidates).append(item)
        verdicts = {c['verdict'] for c in candidates}
        verdict = next(iter(verdicts)) if len(verdicts) == 1 else 'INSUFFICIENT_EVIDENCE'
        why = 'Conflicting accepted contracts require review.' if len(verdicts) > 1 else ('No accepted contract covers both requested endpoints.' if not candidates else candidates[0]['why'])
        return {'source': source, 'target': target, 'domain': domain, 'concept': concept, 'verdict': verdict,
                'why': why, 'evidence': sorted({e for c in candidates for e in c['evidence']}),
                'counterevidence': sorted({e for c in candidates for e in c['counterevidence']}),
                'scope': {'source': source, 'target': target, 'domain': domain},
                'contracts': candidates, 'scoped_results': contextual,
                'qualification': 'Advisory only. No codec, writer, or runtime permission is enabled.',
                'safe_assumptions': sorted({s for c in candidates for s in c.get('safe_assumptions', [])}) if len(verdicts) == 1 else [],
                'unsafe_assumptions': sorted({s for c in candidates + contextual for s in c.get('unsafe_assumptions', [])}),
                'known_successful_ports': [p for c in candidates for p in c.get('successful_ports', [])],
                'known_failed_ports': [p for c in candidates for p in c.get('failed_ports', [])],
                'next_discriminator': 'Select exact builds and any required concept; measure the domain boundary.' if not candidates else ' / '.join(c['next_discriminator'] for c in candidates)}

    def audit_sources(self, root):
        """Explicit disk check; loading a graph never scans the user's corpus."""
        root = Path(root).resolve()
        rows = []
        for item in self.evidence.values():
            path = (root / item['locator'].split('#')[0]).resolve()
            if not path.is_relative_to(root):
                raise GraphError('source locator escapes evidence root')
            actual = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
            rows.append({'evidence': item['id'], 'status': 'MATCH' if actual == item['sha256'] else 'MISSING' if actual is None else 'DRIFT', 'actual': actual})
        return rows

def review_delta(path, accepted_hashes=()):
    """Read a tandem delta without trusting its self-declared acceptance.

    Returns a proposal. Integration is a separate reviewed edit of the graph;
    runtime observations do not mutate canonical guidance by being dropped here.
    """
    raw = Path(path).read_bytes()
    if len(raw) > 16 * 1024 * 1024:
        raise GraphError('delta exceeds bounded intake')
    digest = hashlib.sha256(raw).hexdigest()
    payload = json.loads(raw)
    return {'sha256': digest, 'status': 'REVIEWED_INPUT' if digest in accepted_hashes else 'PENDING_REVIEW',
            'payload': payload, 'qualification': 'Failure is evidence about the measured layer, not conceptual impossibility.'}
