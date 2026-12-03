"""按门店与饰面出具生效版本单。

单页不另建检索链路：始终通过现有 ``Desk.lookup``（``POST /api/find-swatch``
同一入口）读取当前生效版目录、词典与授权，再把回执整理成可对账的版本单。
词频与名次的门店/饰面隔离在 ``display_recall`` 内完成，本模块只负责
把同一输入的名次、召回计数和对象修订号固化为一张单。
"""

from pathlib import Path
import sys

from .desk import Desk, principal
from .primitives import Problem, decode, fingerprint, record


def read_message(source):
    stream = sys.stdin if source == '-' else None
    raw = stream.read() if stream is not None else Path(source).read_text(encoding='utf-8')
    return record(decode(raw), 'input')


def sheet_request(branch, finish, query, *, at=None, mode='floor',
                  gray_enabled=True, limit=20, request=None, locale=None):
    branch = str(branch).strip()
    finish = str(finish).strip()
    if not branch or not finish:
        raise Problem('SHEET_SCOPE_REQUIRED', 'branch/finish')
    if not isinstance(query, str) or not query.strip():
        raise Problem('EMPTY_SEARCH', 'query')
    facts = {'branch': branch, 'finish': finish, 'mode': mode,
             'gray_enabled': bool(gray_enabled)}
    if locale:
        facts['locale'] = str(locale)
    message = {'query': query, 'facts': facts, 'limit': int(limit)}
    if at is not None:
        message['at'] = int(at)
    message['request'] = request or 'sheet-' + fingerprint(message)[:20]
    return message


def _version_line(row):
    details = row.get('details') or {}
    return {
        'rank': row['rank'],
        'key': row['key'],
        'label': row['label'],
        'revision': row['revision'],
        'group': row.get('group'),
        'build': details.get('build'),
        'reason': row['reason'],
        'score': row['score'],
        'sources': list(row.get('sources', ())),
        'matched': list(row.get('matched', ())),
        'until': row.get('until'),
    }


def summarize_sheet(message, receipt):
    facts = message['facts']
    return {
        'sheet': 'effective-version',
        'scope': {'branch': facts['branch'], 'finish': facts['finish'],
                  'mode': facts.get('mode', 'floor')},
        'at': message.get('at'),
        'request': receipt.get('request', message['request']),
        'query': message['query'],
        'edition': receipt['edition'],
        'settings_stamp': receipt['settings_stamp'],
        'versions': receipt['versions'],
        'status': receipt['status'],
        'recall_counts': {
            'considered': receipt['metrics']['considered'],
            'eligible': receipt['metrics']['eligible'],
            'withheld': receipt['metrics']['withheld'],
            'rendered': receipt['metrics']['rendered'],
            'indexed': receipt['metrics']['indexed'],
            'query_coverage': receipt['metrics']['query_coverage'],
            'paths': dict(receipt['retrieval_paths']),
        },
        'filters': receipt['filters'],
        'effective_versions': [_version_line(row) for row in receipt['rows']],
        'business_result': receipt.get('business_result'),
        'branch_release': receipt.get('branch_release'),
    }


def build_effective_sheet(desk, message, *, role='reader', identity='sheet-console'):
    """用现有样板查询接口出单；``message`` 与 find-swatch 请求同构。"""
    if not isinstance(message, dict):
        raise Problem('OBJECT_REQUIRED', 'body')
    reader = principal(role, identity)
    receipt = desk.lookup(message, reader)
    return summarize_sheet(message, receipt)


def sheet_from_args(desk, args):
    if getattr(args, 'input', None):
        message = read_message(args.input)
    else:
        if not getattr(args, 'branch', None) or not getattr(args, 'finish', None) \
                or not getattr(args, 'query', None):
            raise Problem('SHEET_SCOPE_REQUIRED', 'branch/finish/query')
        message = sheet_request(
            args.branch, args.finish, args.query, at=args.at, mode=args.mode,
            gray_enabled=args.gray, limit=args.limit, request=args.request,
            locale=getattr(args, 'locale', None))
    target = desk if isinstance(desk, Desk) else Desk(args.db)
    return build_effective_sheet(target, message, role=getattr(args, 'role', 'reader'))
