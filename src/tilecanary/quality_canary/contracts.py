from dataclasses import dataclass, field
from typing import Mapping

from ..primitives import Problem, integer, real, text, words


@dataclass(frozen=True)
class Decision:
    hit: object
    eligible: bool
    reason: str
    value: float = 0.0
    details: Mapping = field(default_factory=dict)

    def alternatives(self):
        return self.hit.row['key'], self.reason


def allow(hit, reason, value, **evidence):
    return Decision(hit, True, reason, value, evidence)


def refuse(hit, reason, **evidence):
    return Decision(hit, False, reason, 0.0, evidence)


@dataclass(frozen=True)
class SwatchVocabulary:
    branch: str
    finish: str
    mode: str
    gray_enabled: bool

    @classmethod
    def read(cls, values):
        supported = {'branch', 'finish', 'gray_enabled', 'locale', 'mode'}
        unknown = sorted(values.keys() - supported)
        if unknown:
            raise Problem('UNKNOWN_QUERY_FACT', unknown[0])
        gray_enabled = values.get('gray_enabled')
        if type(gray_enabled) is not bool:
            raise Problem('QUERY_BOOLEAN_REQUIRED', 'gray_enabled')
        parsed = cls(
            branch=text(values.get('branch'), 'branch'),
            finish=text(values.get('finish'), 'finish'),
            mode=text(values.get('mode'), 'mode'),
            gray_enabled=gray_enabled,
        )
        return parsed
