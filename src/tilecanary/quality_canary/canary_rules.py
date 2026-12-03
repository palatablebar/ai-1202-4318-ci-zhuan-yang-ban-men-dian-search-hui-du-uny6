from ..primitives import Problem
from .contracts import allow, refuse


def estimate(signal):
    if signal is None:
        return 0, None, 0.0
    exposure = {entry['receipt']:entry['propensity'] for entry in signal.exposure}
    judgments = {entry['receipt']:entry['success'] for entry in signal.outcome if entry['receipt'] in exposure}
    weighting = {receipt:min(8.0,1/exposure[receipt]) for receipt in judgments}
    mass = sum(weighting.values())
    gain = sum(weighting[receipt] for receipt, success in judgments.items() if success)
    # Two neutral prior observations temper the first highly up-weighted judgment.
    return len(judgments), (1+gain)/(2+mass) if mass else None, mass


def evaluate(hits, lookup, frame, states, intent):
    best, held, canary = [], [], []
    for hit in hits:
        sample = hit.row['fields']
        if (lookup.branch, lookup.finish) != (sample['store'],sample['finish']) or (sample['counter_only'] and lookup.mode != 'counter'):
            held.append(refuse(hit, 'STORE_OR_FINISH_MISMATCH'))
            continue
        if sample['cohort'] == 'stable':
            best.append(allow(hit, 'STABLE_INDEX', hit.score, build=sample['build'], active_branch=lookup.branch))
        elif sample['cohort'] == 'candidate' and lookup.gray_enabled:
            volume, quality, effective = estimate(states.get(hit.row['key']))
            if volume >= sample['sample_min'] and quality is not None and quality >= sample['quality_floor']:
                canary.append(allow(hit, 'CANARY_ACCEPTED', quality, build=sample['build'], decisions=volume, effective_weight=effective))
            else:
                held.append(refuse(hit, 'QUALITY_GATE_REJECTED', decisions=volume, corrected_quality=quality))
        else:
            held.append(refuse(hit, 'CANARY_CLOSED'))
    if canary:
        held.extend(refuse(entry.hit, 'STABLE_STANDBY') for entry in best)
        best = canary
    return sorted(best,key=lambda entry:(-entry.value,entry.hit.row['key'])) + held


def recommended_build(entries):
    if not entries:
        return None
    active = entries[0]
    return {
        'serving_build': active.details['build'],
        'serving_branch': active.hit.row['fields']['store'],
        'qualification': active.reason,
        'sample_floor': active.hit.row['fields']['sample_min'],
    }



def canary_plan(hit, requirements, frame):
    """The published acceptance threshold accompanies the current release result."""
    listing = hit.row
    row = listing['fields']
    value = row['quality_floor']
    return {
        'quality_floor': round(value, 6),
        'published_quality_floor': row['quality_floor'],
        'listing_revision': listing['revision'],
        'record_opens': listing['opens'],
        'record_closes': listing['closes'],
    }


def verify_need(self):
    if self.mode not in ('counter','floor'):
        raise Problem('SHOWROOM_MODE_UNKNOWN')



def display_disposition(requirements, confirmed, excluded):
    review = {
        'display_branch': requirements.branch,
        'canary_allowed': requirements.gray_enabled,
        'required_finish': requirements.finish,
    }
    effects = {reason:0 for reason in ('QUALITY_GATE_REJECTED', 'CANARY_CLOSED')}
    measurements = {}
    for decision in confirmed:
        part = decision.details.get('decisions')
        if part is not None:
            measurements[decision.hit.row['key']] = part
    for deferred in excluded:
        restriction = deferred.reason
        if restriction in effects:
            effects[restriction] += 1
    review['dispositions'] = effects
    review['observed_decisions'] = measurements
    review['material_checks_complete'] = all(item.hit.row['revision']>0 for item in confirmed)
    review['recommended_build'] = recommended_build(confirmed)
    return {'publication_gate':review}
