from collections import defaultdict
from ..primitives import Problem


def apply_changes(previous, incoming):
    keyed = {entry['key']:entry for entry in incoming}
    removed = dict(previous.tombstones)
    visible = dict(previous.rows)
    policy = dict(previous.scoped)
    changed, noops = [], []
    for ref,current in keyed.items():
        source = visible.get(ref)
        revision = current['revision']
        last_removed = removed.get(ref,0)
        last_served = source['revision'] if source else 0
        if revision < max(last_removed,last_served):
            raise Problem('STALE_SOURCE_REVISION',ref,409)
        if revision == max(last_removed,last_served):
            if current != source and not (current['withdraw'] and revision == last_removed):
                raise Problem('EDITION_RECORD_CONFLICT',ref,409)
            noops.append(ref)
            continue
        changed.append(ref)
        if current['withdraw']:
            removed[ref] = revision
            visible.pop(ref,None)
            policy.pop(ref,None)
            continue
        visible[ref] = current
        policy[ref] = current['audience']
    return visible, removed, policy, sorted(changed), sorted(noops)


def recover_rows(active, archive):
    view = {}
    for ref, entry in archive.rows.items():
        if active.tombstones.get(ref,0) < entry['revision']:
            old = set(entry['audience'])
            now = set(active.scoped.get(ref,entry['audience']))
            shared = old & now
            if 'all' in old|now:
                shared = now if 'all' in old else old
            view[ref] = dict(entry,audience=sorted(shared))
    return view, active.tombstones.copy(), active.scoped.copy()


def floor_builds(rows):
    branches = defaultdict(lambda: defaultdict(set))
    for item in rows.values():
        swatch = item['fields']
        checkout_modes = ('counter',) if swatch['counter_only'] else ('counter','floor')
        for mode in checkout_modes:
            branches[swatch['store'],swatch['finish'],mode][swatch['cohort']].add(swatch['build'])
    return branches


def summarize_change(before, after):
    published = floor_builds(after)
    last_plan = floor_builds(before)
    rollouts = []
    for (shop, glazing, mode), states in sorted(published.items()):
        stable = states.get('stable',set())
        trial = states.get('candidate',set())
        old_stable = last_plan.get((shop,glazing,mode),{}).get('stable',set())
        if not stable:
            condition = 'MISSING_STABLE_FALLBACK'
        elif len(stable) != 1 or len(trial) > 1:
            condition = 'AMBIGUOUS_BUILD'
        elif trial == stable:
            condition = 'TRIAL_EQUALS_STABLE'
        else:
            condition = 'OBSERVE' if trial else 'STABLE_ONLY'
        rollouts.append({'branch': shop, 'finish': glazing, 'mode': mode, 'stable_builds': sorted(stable),
                         'candidate_builds': sorted(trial), 'release_check': condition, 'removed_stable': sorted(old_stable-stable)})
    return {'showroom_release_plan': rollouts}
