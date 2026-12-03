from functools import lru_cache
from .contracts import Hit, Retrieval, visible_listing
from .postings import Postings, domain_lane, rank_fuse
from ..primitives import Problem, decode, stable


@lru_cache(maxsize=12)
def catalog_slice(number, seal, feed):
    return Postings(decode(feed))


def scope_of(facts):
    facts = facts or {}
    branch, finish = facts.get('branch'), facts.get('finish')
    if isinstance(branch, str) and isinstance(finish, str) and branch.strip() and finish.strip():
        return branch.strip(), finish.strip()
    return None


def collect_hits(rows, dictionary, latest, budget, scope=None):
    if not rows or not dictionary.positive:
        return (),dict.fromkeys(('lexical','facet','domain'),0)
    document_set = catalog_slice(latest.number,latest.stamp,stable(rows))
    unmasked = document_set.eligible(dictionary.excluded)
    terms = dictionary.positive
    indexed = document_set.lexical(terms,unmasked)
    nearby = document_set.secondary(terms,unmasked)
    labeled = domain_lane(document_set,dictionary,indexed.keys()|nearby.keys())
    lane_data = {'lexical':indexed,'facet':nearby,'domain':labeled}
    ledger = rank_fuse(lane_data,budget)
    if scope is None:
        compact_ledger = ledger
        sizes = {side:len(available) for side,available in lane_data.items()}
    else:
        # 本单名次与召回计数只在 (门店,饰面) 生效切片内竞争；
        # 跨店/异饰面候选仍保留在总候选流里，由业务裁决给出 STORE_OR_FINISH_MISMATCH。
        scoped_background, scoped_total = document_set.scope_background(scope)
        scoped_indexed = document_set.lexical(terms,unmasked,background=scoped_background,token_total=scoped_total)
        def in_scope(reference):
            fields = document_set.documents[reference].get('fields') or {}
            return fields.get('store') == scope[0] and fields.get('finish') == scope[1]
        scope_keys = {reference for reference in ledger if in_scope(reference)}
        scoped_lanes = {
            'lexical': {name:weight for name,weight in scoped_indexed.items() if name in scope_keys},
            'facet': {name:weight for name,weight in nearby.items() if name in scope_keys},
            'domain': {name:weight for name,weight in labeled.items() if name in scope_keys},
        }
        compact_ledger = rank_fuse(scoped_lanes,budget)
        sizes = {side:len(available) for side,available in scoped_lanes.items()}
    ordered = sorted(ledger,key=lambda item:(-ledger[item][0],item))
    compact = tuple(Hit(document_set.documents[item],
                       compact_ledger[item][0] if item in compact_ledger else ledger[item][0],
                       compact_ledger[item][1] if item in compact_ledger else ledger[item][1],
                       document_set.matched(item,terms),latest.number) for item in ordered)
    return compact,sizes


def retrieve(intent, edition, frame, live):
    versions = {intent.edition,edition.number,live.edition}
    if len(versions)!=1 or intent.stamp!=edition.stamp:
        raise Problem('RETRIEVAL_VERSION_CHANGED',status=409)
    rows = [edition.rows[name] for name in sorted(edition.rows)
            if visible_listing(edition.rows[name],frame.actor,frame.at,live.states.get(name))]
    found,sizes = collect_hits(rows,intent,edition,max(16,frame.size*4),scope=scope_of(intent.facts))
    return Retrieval(edition.number,edition.stamp,found,len(rows),sizes)
