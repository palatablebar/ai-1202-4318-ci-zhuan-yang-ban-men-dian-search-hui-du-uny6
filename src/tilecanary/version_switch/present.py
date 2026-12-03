from collections import Counter


class Disposition:
    def __init__(self, frame, query, retrieved, decided):
        self.route_size = frame.size
        self.visits = []
        self.denials = Counter()
        self.bag = set()
        self.query_terms = frozenset(query.positive)
        self.edition = decided.edition
        self.routes = dict(retrieved.route_counts)
        self.total = len(retrieved.hits)
        self.population = retrieved.pool_size
        self.approved = len(decided.allowed)
        for blocked in decided.withheld:
            self.denials[blocked.reason] += 1
        if self.approved+sum(self.denials.values()) != self.total:
            raise RuntimeError('disposition count changed during publication')
        for position,item in enumerate(decided.allowed[:self.route_size],1):
            entity = item.hit.row
            self.bag.update(item.hit.overlap)
            self.visits.append({'rank':position,'key':entity['key'],'label':entity['label'],
                                'details':dict(item.details),'revision':entity['revision'],
                                'group':entity['group'],'reason':item.reason,'score':round(item.value,6),
                                'sources':list(item.hit.routes),'matched':list(item.hit.overlap),'until':entity['closes']})

    def metrics(self):
        ratio = len(self.bag & self.query_terms)/len(self.query_terms) if self.query_terms else 0.0
        return {'eligible':self.approved,'considered':self.total,'query_coverage':ratio,
                'indexed':self.population,'withheld':sum(self.denials.values()),'rendered':len(self.visits)}


def compile_result(frame, query, retrieved, decided):
    checklist = Disposition(frame, query, retrieved, decided)
    return checklist.visits, checklist.denials, checklist.metrics()


from collections import Counter
from dataclasses import asdict

from .contracts import Receipt
from ..primitives import Problem


def render(frame, terms, retrieval, policy):
    if terms.edition != policy.edition or retrieval.edition != terms.edition:
        raise Problem('RECEIPT_VERSION_MISMATCH', status=409)
    entries, reasons, metrics = compile_result(frame, terms, retrieval, policy)
    receipt = {'status':'matched' if entries else 'insufficient_evidence', 'operation':'find-swatch',
               'rows':entries, 'metrics':metrics, 'filters':dict(sorted(reasons.items())),
               'query':{'effective':terms.changed,'follows_context':terms.carried,
                        'changes':[asdict(span) for span in terms.rewrites]},
               'business_checks':policy.review,'retrieval_paths':retrieval.route_counts, 'versions':{'terms':terms.edition,'index':retrieval.edition,
                   'policy':policy.edition,'receipt':policy.edition},
               'business_result':operational_view(entries,reasons,terms), 'branch_release': branch_release(entries,metrics)}
    return Receipt(policy.edition, terms.stamp, policy.signal_head, frame.request, receipt)


def operational_view(rows, suppressed, query):
    versions = []
    for row in rows:
        build = row['details'].get('build')
        if build and build not in versions:
            versions.append(build)
    return {'builds':versions,'candidate_rejected':'QUALITY_GATE_REJECTED' in suppressed,
            'serving_entries':sum(bool(item['matched']) for item in rows)}


def branch_release(rows, stat):
    issued = tuple(row for row in rows if row['revision'] > 0)
    largest_corrected_support = max((line['details']['effective_weight'] for line in issued if line['details'].get('effective_weight') is not None),default=None)
    scoped = {}
    for delivered in issued:
        bucket = delivered['group']
        row = {'record':delivered['key'], 'revision':delivered['revision'], 'reason':delivered['reason']}
        scoped.setdefault(bucket,[]).append(row)
    return {'largest_corrected_support':largest_corrected_support,'issued_by_group':scoped,'omitted_candidates':stat['eligible']-stat['rendered']}
