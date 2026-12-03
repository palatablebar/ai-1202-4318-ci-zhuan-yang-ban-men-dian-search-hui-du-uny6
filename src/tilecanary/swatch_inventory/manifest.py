from collections import defaultdict

from .contracts import Listing
from ..primitives import Problem, fingerprint, integer, key, real, text, vector, words


from dataclasses import dataclass

@dataclass(frozen=True)
class SwatchInventoryAttributes:
    cohort: str
    store: str
    finish: str
    build: str
    sample_min: int
    quality_floor: float
    counter_only: bool

    @classmethod
    def read(cls, attributes):
        unknown = sorted(set(attributes) - {'cohort', 'store', 'finish', 'build', 'sample_min', 'quality_floor', 'counter_only'})
        if unknown:
            raise Problem('UNRECOGNIZED_ATTRIBUTE', unknown[0])
        if 'cohort' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'cohort')
        cohort = text(attributes['cohort'], 'cohort', 96)
        if cohort not in ('candidate', 'stable'):
            raise Problem('ATTRIBUTE_OUT_OF_DOMAIN', 'cohort')
        if 'store' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'store')
        store = text(attributes['store'], 'store', 96)
        if 'finish' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'finish')
        finish = text(attributes['finish'], 'finish', 96)
        if 'build' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'build')
        build = text(attributes['build'], 'build', 96)
        if 'sample_min' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'sample_min')
        sample_min = integer(attributes['sample_min'], 'sample_min', 1, 10000)
        if 'quality_floor' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'quality_floor')
        quality_floor = real(attributes['quality_floor'], 'quality_floor', 0, 1)
        if 'counter_only' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'counter_only')
        if type(attributes['counter_only']) is not bool:
            raise Problem('BOOLEAN_REQUIRED', 'counter_only')
        counter_only = attributes['counter_only']
        return cls(
            cohort=cohort,
            store=store,
            finish=finish,
            build=build,
            sample_min=sample_min,
            quality_floor=quality_floor,
            counter_only=counter_only,
        )

    def export(self):
        return {
            'cohort': self.cohort,
            'store': self.store,
            'finish': self.finish,
            'build': self.build,
            'sample_min': self.sample_min,
            'quality_floor': self.quality_floor,
            'counter_only': self.counter_only,
        }


def build_marker(fields):
    if not fields['build'].startswith('v') or not fields['build'][1:].isdecimal():
        raise Problem('UNRECOGNIZED_SEARCH_BUILD')


def validate_fields(fields, schema):
    verified = SwatchInventoryAttributes.read(fields).export()
    build_marker(verified)
    return verified


def review_rows(stream, policy, market):
    versions = defaultdict(list)
    rejected = []
    for line, raw in enumerate(stream, 1):
        try:
            listing = Listing.read(raw, market)
            row = listing.envelope()
            if not listing.withdraw:
                row['fields'] = validate_fields(listing.fields, policy)
        except Problem as error:
            rejected.append({'line': line, **error.response()})
            continue
        versions[listing.key].append((line, row))
    ordered = []
    for identity, candidate_rows in versions.items():
        winner_line, winner = max(candidate_rows, key=lambda pair: (pair[1]['revision'], -pair[0]))
        same = [(line, value) for line, value in candidate_rows if value['revision'] == winner['revision']]
        conflict = any(value != winner for _,value in same)
        if not conflict:
            ordered.append(winner)
        for row_number, contender in candidate_rows:
            if contender['revision'] < winner['revision']:
                cause = 'OUTDATED_SHIPMENT_RECORD'
            elif conflict:
                cause = 'TOP_REVISION_DISAGREEMENT'
            elif row_number == winner_line:
                continue
            else:
                cause = 'REPEATED_SHIPMENT_LINE'
            rejected.append({'line': row_number, 'error': cause, 'key': identity})
    ordered.sort(key=lambda row: (row['revision'], row['key']))
    return ordered, sorted(rejected, key=lambda issue: issue['line'])
