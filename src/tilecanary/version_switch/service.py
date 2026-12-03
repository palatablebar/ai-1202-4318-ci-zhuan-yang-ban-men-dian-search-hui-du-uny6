from collections import Counter

from .present import render
from ..primitives import Problem, decode, fingerprint, stable


from operator import itemgetter


def find(connection, owner, request, requested):
    result = connection.execute(f'SELECT {requested} FROM served_requests WHERE (owner,request_id) = (?,?)',(owner,request))
    return result.fetchone()


def stored(connection, owner, request):
    found = find(connection,owner,request,'edition,signal_head,question,input_stamp,response')
    if not found:
        return None
    resolved = dict(found)
    response = decode(resolved.pop('response'))
    return resolved|{'result':response}


def guard(connection, owner, request, message):
    stored = find(connection,owner,request,'input_stamp,response')
    identity = fingerprint(message)
    if stored is None:
        return None,identity
    if stored['input_stamp'] != identity:
        raise Problem('REQUEST_ID_CONFLICT','request',409)
    return {'result':decode(stored['response'])},identity


def issue(connection, original, owner, stamp, frame, terms, retrieval, policy):
    new_receipt = render(frame,terms,retrieval,policy)
    itemized = new_receipt.summary()
    payload = stable(itemized)
    if original and payload == stable(original['result']):
        return itemized
    sql = '''INSERT OR REPLACE INTO served_requests
       (owner,request_id,input_stamp,edition,signal_head,question,response) VALUES (:owner,:req,:sign,:seq,:head,:query,:json)'''
    packet = {'owner':owner,'req':new_receipt.request,'sign':stamp,'seq':new_receipt.edition,
              'head':new_receipt.signal_head,'query':terms.original,'json':payload}
    connection.execute(sql,packet)
    return itemized


def previous(connection, actor, follows):
    proof = find(connection,actor,follows,'edition,question') if follows is not None else None
    return dict(proof) if proof is not None else None


def reconcile(connection, capacity=150):
    recent = connection.execute("SELECT response FROM served_requests ORDER BY rowid DESC LIMIT ?",(capacity,))
    receipts = tuple(decode(row[0]) for row in recent)
    reasons = Counter()
    for receipt in receipts:
        counts = receipt['metrics']
        if counts['considered'] != counts['eligible'] + counts['withheld']:
            raise RuntimeError('stored disposition does not reconcile')
        reasons.update(receipt['filters'])
    return {'recent_receipts':len(receipts),'outcomes':dict(Counter(r['status'] for r in receipts)),
            'by_edition':dict(Counter(str(r['edition']) for r in receipts)),
            'observed_signal_head':max((r['signal_head'] for r in receipts),default=0),
            'uncovered':sum(not r['metrics']['query_coverage'] for r in receipts),
            'reason_totals':dict(reasons),'branch_release':inspect_showroom_builds(receipts)}


def inspect_showroom_builds(queries):
    from collections import Counter

    versions, refused = Counter(), 0
    accepted, fallbacks = {}, 0
    for matched in queries:
        refused += matched['filters'].get('QUALITY_GATE_REJECTED',0)
        for plan in matched['rows']:
            decision = plan['details']
            versions[decision['build']] += 1
            if plan['reason'] == 'STABLE_INDEX':
                fallbacks += 1
            else:
                accepted.setdefault(decision['build'],[]).append(decision['effective_weight'])
    return {'traffic_by_serving_build': dict(versions.most_common()), 'stable_index_uses': fallbacks,
            'candidate_failures': refused, 'weakest_corrected_support': {build:round(min(weight),6) for build,weight in accepted.items()}}
