"""门店+饰面「生效版本单」的回归约束。

覆盖任务约定的四条行为：
1. 词频与名次按 (门店, 饰面) 生效切片隔离；只增撤别店/异饰面样板时，
   相同输入的名次、分数与召回计数保持一致。
2. 只搜短工艺代号时，正文没有代号但标签对得上的合规版本也要进榜，
   且标签证据计入 matched 与 query_coverage。
3. 本店本饰面样板发布/撤回后，下一张单按当前生效目录重估，
   撤掉的样板退出结果，新发布的样板进入。
4. 生效版本单复用现有 find-swatch 查询接口，并可经 sheet 命令出具。
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from tilecanary.desk import Desk, principal
from tilecanary.sheet import build_effective_sheet, sheet_request
from tests import Workspace

AT = 1796176800
OPEN = AT - 3600
CLOSE = AT + 30 * 86400
ROOT = Path(__file__).resolve().parents[1]


def swatch(key, store, finish, *, label=None, body='', tags=(), cohort='stable',
           revision=1, group=None, market='showroom', audience=('reader', 'reviewer'),
           build='v1', counter_only=False, quality_floor=0.55, sample_min=2):
    return {
        'key': key, 'revision': revision,
        'label': label if label is not None else key,
        'body': body, 'market': market, 'group': group or store,
        'opens': OPEN, 'closes': CLOSE, 'audience': list(audience),
        'tags': list(tags),
        'fields': {'build': build, 'cohort': cohort, 'counter_only': counter_only,
                   'finish': finish, 'quality_floor': quality_floor,
                   'sample_min': sample_min, 'store': store},
    }


def withdraw(key, revision):
    return {'key': key, 'revision': revision, 'withdraw': True}


def chain_v1():
    """新店 newstore/matte 样板少；大店 mega 批量上新抬高连锁词频；
    另有别店同饰面、同店异饰面、别店异饰面的对照样板。"""
    rows = [
        swatch('ns-code', 'newstore', 'matte', label='柔光压花样板',
               body='柔光砖面采用细腻压花工艺，铺贴后纹理连贯，适合客厅地面展示。',
               tags=['瓷砖', '样板', '柔光', 'GY-07']),
        swatch('ns-plain', 'newstore', 'matte', label='素面哑光样板',
               body='素面哑光砖体，表面无多余纹理，搭配同色填缝剂效果干净。',
               tags=['瓷砖', '样板', '素面', '哑光']),
    ]
    for i in range(8):
        rows.append(swatch(
            f'mega-hot-{i:02d}', 'mega', 'matte', label=f'大店爆款上新{i}',
            body='爆款素面哑光瓷砖批量上新，素面工艺稳定，哑光质感强烈，连锁门店统一铺货。' * 2,
            tags=['瓷砖', '样板', '素面', '哑光', '爆款', '上新']))
    rows.append(swatch('ot-matte', 'othertown', 'matte', label='别店素面哑光',
                       body='别店素面哑光样板，素面工艺，哑光表面。',
                       tags=['瓷砖', '素面', '哑光']))
    rows.append(swatch('ns-glaze', 'newstore', 'glaze', label='新店釉面色卡',
                       body='釉面亮面瓷砖色卡，反光度高，工艺代号 GY-07 用于釉面系列。',
                       tags=['瓷砖', '样板', '釉面', 'GY-07']))
    rows.append(swatch('ot-glaze', 'othertown', 'glaze', label='别店釉面代号',
                       body='别店釉面样板，工艺代号 GY-07，标签对齐。',
                       tags=['釉面', 'GY-07']))
    return rows


def signature(receipt):
    return [(row['key'], row['rank'], row['score'], tuple(row['sources']),
             tuple(row['matched']), row['reason']) for row in receipt['rows']]


class TestEffectiveSheet(Workspace):
    def install_rows(self, rows, batch, expected=0, at=AT):
        staged = self.desk.stage({'batch': batch, 'rows': rows})
        self.assertEqual(staged['quarantine'], [], staged['quarantine'])
        return self.desk.release({'batch': batch, 'expected': expected, 'at': at})

    def sheet(self, query, request, *, branch='newstore', finish='matte', at=AT,
              gray_enabled=False, limit=20, role='reader', db=None):
        desk = self.desk if db is None else Desk(db)
        message = {'at': at, 'request': request, 'query': query, 'limit': limit,
                   'facts': {'branch': branch, 'finish': finish, 'mode': 'floor',
                             'gray_enabled': gray_enabled}}
        return desk.lookup(message, principal(role, 'sheet-test'))

    def test_out_of_scope_mutations_keep_rank_and_recall_counts(self):
        self.install_rows(chain_v1(), 'sheet-chain-v1')
        code_before = self.sheet('GY-07', 'sheet-code-before')
        plain_before = self.sheet('查 素面', 'sheet-plain-before')

        # 短代号只在本店本饰面的标签里，也必须进榜并留下标签证据。
        self.assertEqual([r['key'] for r in code_before['rows']], ['ns-code'])
        self.assertEqual(code_before['rows'][0]['matched'], ['gy-07'])
        self.assertEqual(code_before['metrics']['query_coverage'], 1.0)
        self.assertEqual(code_before['retrieval_paths'],
                         {'lexical': 1, 'facet': 1, 'domain': 1})
        self.assertEqual([r['key'] for r in plain_before['rows']], ['ns-plain'])
        self.assertEqual(plain_before['retrieval_paths'],
                         {'lexical': 1, 'facet': 1, 'domain': 1})

        # 第二版只增撤「别店或异饰面」样板：大店继续上新、同店釉面撤旧增新。
        out_of_scope = [
            swatch('mega-extra', 'mega', 'matte', label='大店追加爆款上新',
                   body='爆款素面哑光瓷砖追加上新，素面词频继续拉高，哑光铺货。' * 3,
                   tags=['瓷砖', '样板', '素面', '哑光', '爆款', '上新']),
            swatch('ot-matte-new', 'othertown', 'matte', label='别店哑光新增',
                   body='别店素面哑光样板新增，素面工艺，哑光表面。',
                   tags=['瓷砖', '素面', '哑光']),
            withdraw('ns-glaze', 2),
            swatch('ns-glaze-2', 'newstore', 'glaze', label='新店釉面新增',
                   body='新店釉面系列新增色卡，工艺代号 GY-07。',
                   tags=['釉面', 'GY-07']),
        ]
        self.install_rows(out_of_scope, 'sheet-chain-v2-outscope', expected=1, at=AT + 100)

        code_after = self.sheet('GY-07', 'sheet-code-after')
        plain_after = self.sheet('查 素面', 'sheet-plain-after')

        self.assertEqual(signature(code_after), signature(code_before))
        self.assertEqual(code_after['retrieval_paths'], code_before['retrieval_paths'])
        self.assertEqual(code_after['metrics']['rendered'], code_before['metrics']['rendered'])
        self.assertEqual(code_after['metrics']['eligible'], code_before['metrics']['eligible'])
        self.assertEqual(signature(plain_after), signature(plain_before))
        self.assertEqual(plain_after['retrieval_paths'], plain_before['retrieval_paths'])
        self.assertEqual(plain_after['metrics']['rendered'], plain_before['metrics']['rendered'])
        self.assertEqual(plain_after['metrics']['eligible'], plain_before['metrics']['eligible'])

    def test_short_code_shapes_match_tags_without_body_code(self):
        codes = ['GY-07', 'GY07', 'T-1', 'A1', '07', '工01', 'TF_12', '工艺-01']
        for index, code in enumerate(codes):
            with self.subTest(code=code):
                with tempfile.TemporaryDirectory() as directory:
                    db = Path(directory) / 'code.sqlite3'
                    desk = Desk(db)
                    row = swatch('tag-only', 'newstore', 'matte', label='标签对位样板',
                                 body='柔光压花瓷砖样板，纹理细腻，适合地面铺贴展示。',
                                 tags=['瓷砖', '样板', code])
                    staged = desk.stage({'batch': f'code-batch-{index}', 'rows': [row]})
                    self.assertEqual(staged['quarantine'], [])
                    desk.release({'batch': f'code-batch-{index}', 'expected': 0, 'at': AT})
                    result = self.sheet(code, f'code-request-{index}', db=db)
                    self.assertEqual([r['key'] for r in result['rows']], ['tag-only'])
                    self.assertTrue(result['rows'][0]['matched'], code)
                    self.assertEqual(result['metrics']['query_coverage'], 1.0)

    def test_inscope_publish_and_withdraw_reestimates_next_sheet(self):
        self.install_rows([
            swatch('ns-old', 'newstore', 'matte', label='素面哑光旧样板',
                   body='素面哑光旧款砖体，表面干净。', tags=['瓷砖', '样板', '素面', '哑光']),
            swatch('ns-code', 'newstore', 'matte', label='柔光压花样板',
                   body='柔光压花工艺，标签携带短代号。', tags=['瓷砖', '样板', 'GY-07']),
        ], 'sheet-inscope-v1')
        old_plain = self.sheet('查 素面', 'inscope-plain-1')
        self.assertEqual([r['key'] for r in old_plain['rows']], ['ns-old'])
        code_old = self.sheet('GY-07', 'inscope-code-1')
        self.assertEqual(code_old['rows'][0]['key'], 'ns-code')
        self.assertEqual(code_old['rows'][0]['revision'], 1)

        # 本店本饰面：撤回 ns-old（revision 2），发布 ns-new 与修订版 ns-code。
        self.install_rows([
            withdraw('ns-old', 2),
            swatch('ns-new', 'newstore', 'matte', label='素面哑光新样板',
                   body='新一代素面哑光砖体，素面工艺更稳定，哑光质感更细腻。',
                   tags=['瓷砖', '样板', '素面', '哑光', '新品']),
            swatch('ns-code', 'newstore', 'matte', label='柔光压花样板复核版',
                   body='柔光压花工艺，标签携带短代号，本版补充压花标签。',
                   tags=['瓷砖', '样板', 'GY-07', '压花'], revision=2),
        ], 'sheet-inscope-v2', expected=1, at=AT + 200)

        fresh_plain = self.sheet('查 素面', 'inscope-plain-2', at=AT + 200)
        fresh_plain_again = self.sheet('查 素面', 'inscope-plain-3', at=AT + 200)
        keys = [r['key'] for r in fresh_plain['rows']]
        self.assertIn('ns-new', keys)
        self.assertNotIn('ns-old', keys)
        self.assertEqual(signature(fresh_plain_again), signature(fresh_plain))

        fresh_code = self.sheet('GY-07', 'inscope-code-2', at=AT + 200)
        self.assertEqual([r['key'] for r in fresh_code['rows']], ['ns-code'])
        self.assertEqual(fresh_code['rows'][0]['revision'], 2)

        with self.desk.store.transaction() as connection:
            from tilecanary.branch_deployments.service import head
            catalog = head(connection)
            self.assertNotIn('ns-old', catalog.rows)
            self.assertIn('ns-new', catalog.rows)
            self.assertEqual(catalog.rows['ns-code']['revision'], 2)

    def test_inline_finish_qualifier_also_scopes_the_sheet(self):
        self.install_rows(chain_v1(), 'sheet-inline-v1')
        # facts 不直接给 finish，只在查询里写 饰面=matte；作用域必须取改写后的事实。
        message = {'at': AT, 'request': 'sheet-inline-finish', 'query': 'GY-07 饰面=matte',
                   'limit': 20,
                   'facts': {'branch': 'newstore', 'mode': 'floor', 'gray_enabled': False}}
        result = self.desk.lookup(message, principal('reader', 'sheet-test'))
        self.assertEqual([r['key'] for r in result['rows']], ['ns-code'])
        self.assertEqual(result['retrieval_paths'], {'lexical': 1, 'facet': 1, 'domain': 1})

    def test_sheet_builder_uses_existing_query_interface(self):
        self.install_catalog()
        self.install_observations()
        message = sheet_request('north', 'matte', self.case['normal']['query'],
                                 at=self.at, request='sheet-builder-unit')
        report = build_effective_sheet(self.desk, message)
        self.assertEqual(report['sheet'], 'effective-version')
        self.assertEqual(report['scope'],
                         {'branch': 'north', 'finish': 'matte', 'mode': 'floor'})
        self.assertEqual(set(report['versions'].values()), {1})
        self.assertEqual(report['status'], 'matched')
        self.assertEqual(report['effective_versions'][0]['key'], 'desk-a')
        self.assertEqual(report['effective_versions'][0]['revision'], 1)
        self.assertEqual(report['effective_versions'][0]['reason'], 'CANARY_ACCEPTED')
        self.assertEqual(report['recall_counts']['paths'],
                         {'lexical': 2, 'facet': 2, 'domain': 2})

    def test_sheet_cli_emits_effective_version_sheet(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / 'cli.sqlite3'
            env = {**os.environ, 'PYTHONPATH': 'src', 'PYTHONDONTWRITEBYTECODE': '1'}
            bootstrap = subprocess.run(
                [sys.executable, '-m', 'tilecanary', '--db', str(db), 'bootstrap'],
                cwd=ROOT, env=env, capture_output=True, text=True)
            self.assertEqual(bootstrap.returncode, 0, bootstrap.stderr)
            run = subprocess.run(
                [sys.executable, '-m', 'tilecanary', '--db', str(db), 'sheet',
                 '--branch', 'north', '--finish', 'matte',
                 '--query', self.case['normal']['query'], '--at', str(self.at),
                 '--request', 'sheet-cli-smoke'],
                cwd=ROOT, env=env, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            report = json.loads(run.stdout)
            self.assertEqual(report['sheet'], 'effective-version')
            self.assertEqual(report['effective_versions'][0]['key'], 'desk-a')
            self.assertEqual(report['versions']['receipt'], 1)
