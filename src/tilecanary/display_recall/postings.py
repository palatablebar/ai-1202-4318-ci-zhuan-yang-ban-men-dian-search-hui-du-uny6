from collections import Counter, defaultdict
from math import log1p
import re
import unicodedata


UNIT = re.compile(r'[\u3400-\u9fff]+|[^\W_]+', re.UNICODE)


def searchable(value):
    return unicodedata.normalize('NFKC', value).casefold()


def fragments(value):
    bits = []
    for word in UNIT.findall(searchable(value)):
        bits.append(word)
        if all('\u3400' <= ch <= '\u9fff' for ch in word):
            bits.extend(word[i:i+2] for i in range(len(word) - 1))
    return bits


from math import atan, log, pi


class Postings:
    def __init__(self, rows):
        self.documents, self.display, self.tags = {}, {}, {}
        self.language_models = {}
        self.collection = Counter()
        self.token_total = 0
        for supplied in rows:
            ref = supplied['key']
            headline = searchable(supplied['label'])
            content = searchable(supplied['body'])
            classifications = tuple(searchable(term) for term in supplied['tags'])
            self.documents[ref] = supplied
            self.display[ref] = headline,content
            self.tags[ref] = classifications
            distribution = Counter(fragments(content))
            distribution.update(fragments(headline)*3)
            for noun in classifications:
                distribution.update(fragments(noun)*2)
            mass = sum(distribution.values())
            self.language_models[ref] = (mass,distribution)
            self.collection.update(distribution)
            self.token_total += mass

    def scope_background(self, scope):
        # 词频只按本单的门店+饰面生效切片重估：别店或异饰面的增撤不得改变
        # 本店本饰面的背景模型，大店上新的高频词也就不会带偏新店排序。
        branch, finish = scope
        background = Counter()
        total = 0
        for reference, (mass, distribution) in self.language_models.items():
            fields = self.documents[reference].get('fields') or {}
            if fields.get('store') == branch and fields.get('finish') == finish:
                background.update(distribution)
                total += mass
        return background, total

    def lexical(self, terms, eligible, *, background=None, token_total=None):
        if background is None:
            background, token_total = self.collection, self.token_total
        lexicon = sorted({symbol for phrase in terms for symbol in fragments(phrase) if symbol in background})
        if len(lexicon) == 0:
            return {}
        prior = {symbol: background[symbol] / token_total for symbol in lexicon} if token_total else {symbol: 0.0 for symbol in lexicon}
        weights = {}
        for candidate in eligible:
            length, distribution = self.language_models[candidate]
            if all(distribution[token] == 0 for token in lexicon):
                continue
            # Score the log-likelihood ratio against the background model.
            log_odds = 0.0
            strength = 40.0
            for token in lexicon:
                upper = distribution[token] + strength*prior[token]
                lower = (length+strength)*prior[token]
                log_odds += log(upper/lower)
            weights[candidate] = 0.5 + atan(log_odds)/pi
        return weights

    def eligible(self, negative):
        denied = {name for name, fields in self.display.items()
                  if any(any(term in field for field in (*fields, *self.tags[name])) for term in negative)}
        return self.documents.keys() - denied

    def tag_covers(self, name, term):
        # 短工艺代号可能只完整写在标签里（含 -/_/空格或中英混排），
        # 按片段集合判断标签是否对得上，而不是要求代号原文出现在正文。
        wanted = set(fragments(term))
        if not wanted:
            return False
        for tag in self.tags[name]:
            if wanted.issubset(set(fragments(tag))):
                return True
        return False

    def matched(self, name, terms):
        title, detail = self.display[name]
        return tuple(term for term in terms
                     if term in title or term in detail or term in self.tags[name]
                     or self.tag_covers(name, term))

    def secondary(self, terms, eligible):
        wanted = set(terms)
        matches = {}
        for handle in eligible:
            profile = self.documents[handle]
            members = frozenset(part for tag in self.tags[handle] for part in UNIT.findall(tag))
            alias = wanted & members
            tag_terms = set(alias) | {term for term in wanted if self.tag_covers(handle, term)}
            direct = sum(unit == profile['group'] or unit == handle for unit in wanted)
            if tag_terms or direct:
                coverage = len(alias)/max(1,len(members))
                matches[handle] = direct * 3 + coverage + len(tag_terms)
        return matches


def rank_fuse(channels, cap):
    ledger = defaultdict(list)
    for label, raw in channels.items():
        ranked = sorted((name for name in raw if raw[name] > 0), key=lambda name: (-raw[name], name))
        for rank, name in enumerate(ranked[:cap], 1):
            ledger[name].append((label, 1.0 / (28 + rank)))
    return {name: (sum(score for _, score in evidence), tuple(lane for lane, _ in evidence))
            for name, evidence in ledger.items()}


from math import sqrt


def domain_lane(postings, intent, candidates):
    descriptors = intent.positive
    qualifier = intent.facts.get('finish')
    if qualifier is not None:
        descriptors = (*descriptors,searchable(str(qualifier)))
    registry = {}
    for reference in candidates:
        source = postings.documents[reference]['fields']
        signatures = []
        for label in ('store', 'finish', 'build'):
            part = source[label]
            clean = ' '.join(map(str,part)) if isinstance(part,(tuple,list)) else str(part)
            signatures.append(searchable(clean))
        retrieved = tuple(sum(token in variant for variant in signatures) for token in descriptors)
        positive = sum(amount*amount for amount in retrieved)
        if positive:
            registry[reference] = sqrt(positive)/max(1,len(signatures))
    return registry
