import argparse
import subprocess
import sys
import json
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'validate_report.py'
spec = importlib.util.spec_from_file_location('validate_report', SCRIPT)
v = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v)


class EditorialReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.doc = self.root / 'candidate.docx'
        self.pdf = self.root / 'candidate.pdf'
        self.doc.write_bytes(b'current docx bytes')
        self.pdf.write_bytes(b'current pdf bytes')
        self.md = self.root / 'report.md'
        self.args = argparse.Namespace(document=str(self.doc), pdf=str(self.pdf), md=str(self.md), stage='chapter')

    ACCEPTED_HEAD = '## 已接受风险\n| 编号 | 检查ID | 位置 | 风险 | 接受人与日期 | 接受理由 | 仍需落实 |\n| --- | --- | --- | --- | --- | --- | --- |\n'
    ACCEPTED = ACCEPTED_HEAD + '| P1-01 | G01-01 | 第一章 | 厂家未书面确认 | 用户，2026-11-06 | 按现稿提交 | 中标后取得确认 |\n'
    LINKED = '第一章；厂家未书面确认；关联 P1-01'

    def report(self, state='通过', issue='', accepted='', evidence='第一章；已对照招标原文核对', verdict='结论：通过。'):
        text = f'''## 报告信息
| 字段 | 值 |
| --- | --- |
| 检查范围 | 当前章节 |
| 文档SHA256 | {v.sha256_file(str(self.doc))} |
| PDF SHA256 | {v.sha256_file(str(self.pdf))} |
| 验收卡覆盖率摘要 | 未映射要求0 |
## 总论与提交判断
{verdict}仅对记录范围作判断。
## 当前问题
{issue}
{accepted}## 下一步建议
按范围使用。
## 检查明细
| 检查ID | 状态 | 检查范围 | 结果与证据 |
| --- | --- | --- | --- |
| G01-01 | {state} | 章节文字 | {evidence} |
'''
        self.md.write_text(text, encoding='utf-8')
        return text

    def test_partial_never_whole_pass(self):
        payload, errors = v.report_payload(self.args, self.report())
        self.assertEqual(errors, [])
        self.assertEqual(payload['status'], 'SCOPED_PASS')
        self.assertFalse(payload['whole_document_pass'])

    def test_not_executed(self):
        payload, errors = v.report_payload(self.args, self.report('受限未执行'))
        self.assertEqual(errors, [])
        self.assertEqual(payload['status'], 'INCOMPLETE')
        self.assertEqual(len(payload['not_executed_checks']), 1)

    def test_problem_row_must_be_listed_as_a_current_issue(self):
        text = self.report('P0', evidence='第一章；缺营业执照复印件', verdict='结论：通过，建议提交。')
        self.assertTrue(any('必须关联同级问题编号' in e for e in v.validate_markdown(text, 'chapter')[0]))

    def test_tender_rows_use_their_own_scope_column(self):
        text = self.report() + (
            '## TENDER-xx 项目特殊要求\n| 状态 | 检查ID | 检查项 | 招标或项目依据 | 检查动作 | 结果与证据 |\n'
            '| --- | --- | --- | --- | --- | --- |\n| 通过 | TENDER-01 | 样品 | 招标第三章 | 核对样品清单 | 第二章；清单齐全 |\n')
        self.md.write_text(text, encoding='utf-8')
        payload, errors = v.report_payload(self.args, text)
        self.assertEqual(errors, [])
        self.assertIn('核对样品清单', [c['scope'] for c in payload['checks']])

    def test_sha_staleness_and_missing_input(self):
        text = self.report()
        self.doc.write_bytes(b'edited after review')
        self.assertTrue(v.report_payload(self.args, text)[1])
        self.doc.unlink()
        self.assertTrue(v.report_payload(self.args, text)[1])

    def test_whole_requires_actual_rows(self):
        text = self.report() + '\nG02-01\n'
        self.args.stage = 'full'
        with patch.object(v, 'built_in_check_ids', return_value=['G01-01', 'G02-01']):
            self.assertTrue(v.report_payload(self.args, text)[1])

    def test_open_issue_blocks(self):
        issue = '| 编号 | 检查ID | 位置 | 依据 | 问题 | 风险 | 建议 | 关闭条件 |\n| P1-01 | G01-01 | 第一章 | 原文 | 漏项 | 不完整 | 补齐 | 复验补齐 |'
        payload, errors = v.report_payload(self.args, self.report('P1', issue))
        self.assertEqual(errors, [])
        self.assertEqual(payload['status'], 'BLOCKED')

    def test_accepted_risk_is_not_an_open_issue(self):
        text = self.report('已接受', accepted=self.ACCEPTED, evidence=self.LINKED)
        self.assertEqual(v.validate_markdown(text, 'chapter')[0], [])
        payload, errors = v.report_payload(self.args, text)
        self.assertEqual(errors, [])
        self.assertEqual(payload['status'], 'SCOPED_PASS')
        self.assertEqual(payload['unclosed_issues'], [])
        self.assertEqual(payload['accepted_risks'][0]['仍需落实'], '中标后取得确认')

    def test_full_report_with_accepted_risk_is_not_plain_pass(self):
        text = self.report('已接受', accepted=self.ACCEPTED, evidence=self.LINKED)
        self.args.stage = 'full'
        with patch.object(v, 'built_in_check_ids', return_value=['G01-01']):
            payload, errors = v.report_payload(self.args, text)
        self.assertEqual(errors, [])
        self.assertEqual(payload['status'], 'PASS_WITH_ACCEPTED_RISK')
        self.assertFalse(payload['whole_document_pass'])

    def test_limited_item_stays_incomplete_when_risk_accepted(self):
        text = self.report('受限未执行', accepted=self.ACCEPTED)
        self.assertEqual(v.report_payload(self.args, text)[0]['status'], 'INCOMPLETE')

    def test_p0_cannot_be_accepted(self):
        accepted = self.ACCEPTED.replace('P1-01', 'P0-01')
        text = self.report('已接受', accepted=accepted, evidence=self.LINKED.replace('P1-01', 'P0-01'))
        self.assertTrue(any('P0 不能接受关闭' in e for e in v.validate_markdown(text, 'chapter')[0]))

    def test_accepted_risk_requires_owner(self):
        accepted = self.ACCEPTED.replace('用户，2026-11-06', '')
        text = self.report('已接受', accepted=accepted, evidence=self.LINKED)
        self.assertTrue(any('接受人与日期' in e for e in v.validate_markdown(text, 'chapter')[0]))

    def test_detail_state_must_follow_acceptance(self):
        text = self.report('P1', accepted=self.ACCEPTED, evidence=self.LINKED)
        self.assertTrue(any('状态应写已接受' in e for e in v.validate_markdown(text, 'chapter')[0]))
        text = self.report('已接受', accepted=self.ACCEPTED)
        self.assertTrue(any('未关联已接受风险' in e for e in v.validate_markdown(text, 'chapter')[0]))

    def test_same_issue_cannot_be_open_and_accepted(self):
        issue = '| 编号 | 检查ID | 位置 | 依据 | 问题 | 风险 | 建议 | 关闭条件 |\n| P1-01 | G01-01 | 第一章 | 本 Skill 验收卡 G01-01 | 漏项 | 不完整 | 补齐 | 复验补齐 |'
        text = self.report('已接受', issue, self.ACCEPTED, self.LINKED)
        self.assertTrue(any('不能同时写在' in e for e in v.validate_markdown(text, 'chapter')[0]))

    def test_cli_success_is_only_validation(self):
        self.report('未执行', verdict='结论：有条件通过，部分检查未执行。')
        result_json = self.root / 'result.json'
        result = subprocess.run([sys.executable, str(SCRIPT),
            '--md', str(self.md), '--document', str(self.doc), '--pdf', str(self.pdf),
            '--stage', 'chapter', '--strict', '--json-out', str(result_json)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('review_status=INCOMPLETE', result.stdout)
        self.assertFalse(json.loads(result_json.read_text(encoding='utf-8'))['whole_document_pass'])
        self.assertEqual(json.loads(result_json.read_text(encoding='utf-8'))['artifacts']['document']['sha256'], v.sha256_file(str(self.doc)))

    def test_strict_whole_or_spot_report_requires_html(self):
        # 只给 Markdown 用户很难读；整本和差异复验必须带 HTML。
        self.report()
        for stage in ('full', 'spot'):
            result = subprocess.run([sys.executable, str(SCRIPT), '--md', str(self.md), '--document', str(self.doc),
                                     '--pdf', str(self.pdf), '--stage', stage, '--strict'], capture_output=True, text=True, encoding="utf-8")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('缺 HTML 用户版', result.stdout)
        self.assertFalse(v.needs_html('chapter'))

    def test_markdown_chapter_without_pdf(self):
        chapter = self.root / 'chapter.md'
        chapter.write_text('# 第一章\n实际章节文字。', encoding='utf-8')
        text = self.report().replace(v.sha256_file(str(self.doc)), v.sha256_file(str(chapter)))
        text = '\n'.join(line for line in text.splitlines() if 'PDF SHA256' not in line)
        self.md.write_text(text, encoding='utf-8')
        self.args.document = str(chapter)
        self.args.pdf = None
        result, errors = v.report_payload(self.args, text)
        self.assertEqual(errors, [])
        self.assertEqual(result['status'], 'SCOPED_PASS')
        self.assertFalse(result['whole_document_pass'])
        self.assertEqual({x['object'] for x in result['not_executed_artifacts']}, {'DOCX', 'PDF'})

    def test_pdf_only_report(self):
        text = '\n'.join(line for line in self.report().splitlines() if '文档SHA256' not in line)
        self.md.write_text(text, encoding='utf-8')
        self.args.document = None
        result, errors = v.report_payload(self.args, text)
        self.assertEqual(errors, [])
        self.assertEqual(result['status'], 'SCOPED_PASS')
        self.assertEqual([x['object'] for x in result['not_executed_artifacts']], ['DOCX'])
        self.assertEqual(set(result['artifacts']), {'pdf'})

    P1_ISSUE = '| 编号 | 检查ID | 位置 | 依据 | 问题 | 风险 | 建议 | 关闭条件 |\n| P1-01 | G01-01 | 第一章 | 本 Skill 验收卡 G01-01 | 漏项 | 不完整 | 补齐 | 复验补齐 |'
    P2_ISSUE = P1_ISSUE.replace('P1-01', 'P2-01')

    def test_only_p2_is_open_minor_not_blocked(self):
        text = self.report('P2', self.P2_ISSUE, evidence='第一章；标点不统一；关联 P2-01')
        self.assertEqual(v.validate_markdown(text, 'chapter')[0], [])
        payload, errors = v.report_payload(self.args, text)
        self.assertEqual(errors, [])
        self.assertEqual(payload['status'], 'OPEN_MINOR')
        self.assertFalse(payload['whole_document_pass'])

    def test_sealed_pdf_alone_can_pass_whole_document(self):
        text = '\n'.join(line for line in self.report().splitlines() if '文档SHA256' not in line)
        self.args.document = None
        self.args.stage = 'sealed_final_review'
        with patch.object(v, 'built_in_check_ids', return_value=['G01-01']):
            payload, errors = v.report_payload(self.args, text)
        self.assertEqual(errors, [])
        self.assertEqual(payload['status'], 'PASS')
        self.assertEqual(payload['not_executed_artifacts'], [])

    def test_full_non_sealed_still_needs_docx(self):
        text = '\n'.join(line for line in self.report().splitlines() if '文档SHA256' not in line)
        self.args.document = None
        self.args.stage = 'final_content_review'
        with patch.object(v, 'built_in_check_ids', return_value=['G01-01']):
            payload, errors = v.report_payload(self.args, text)
        self.assertEqual(payload['status'], 'SCOPED_PASS')

    def test_verdict_must_match_ledger(self):
        cases = [
            ('结论：通过。', 'P1', self.P1_ISSUE, '无保留通过'),
            ('结论：有条件通过。', 'P0', self.P1_ISSUE.replace('P1-01', 'P0-01'), '存在 P0'),
            ('结论：通过。', '受限未执行', '', '受限未执行'),
            ('本轮看了一遍。', '通过', '', '总论首句必须写明结论'),
        ]
        for verdict, state, issue, message in cases:
            with self.subTest(verdict=verdict, state=state):
                level = issue[issue.index('| P') + 2:issue.index('| P') + 6] if issue else ''
                evidence = f'第一章；漏写交付期限；关联 {level}' if issue else '第一章；未提供原件'
                text = self.report(state, issue, evidence=evidence, verdict=verdict)
                self.assertTrue(any(message in e for e in v.validate_markdown(text, 'chapter')[0]), message)

    def test_conditional_verdict_with_p1_is_fine(self):
        text = self.report('P1', self.P1_ISSUE, evidence='第一章；漏写交付期限；关联 P1-01', verdict='结论：需处理 1 项 P1 后复查。')
        self.assertEqual(v.validate_markdown(text, 'chapter')[0], [])

    def test_limited_basis_with_visible_clause_is_accepted(self):
        issue = self.P1_ISSUE.replace('本 Skill 验收卡 G01-01', '第五章“商务要求”第 7 条，物理页映射受限')
        text = self.report('P1', issue, evidence='第一章；漏写交付期限；关联 P1-01', verdict='结论：有条件通过。')
        self.assertEqual(v.validate_markdown(text, 'chapter')[0], [])
        bare = self.P1_ISSUE.replace('本 Skill 验收卡 G01-01', '物理页映射受限')
        text = self.report('P1', bare, evidence='第一章；漏写交付期限；关联 P1-01', verdict='结论：有条件通过。')
        self.assertTrue(v.validate_markdown(text, 'chapter')[0])

    def test_quoted_residual_placeholder_is_evidence_not_template_leftover(self):
        evidence = '物理页 33；残留 `{{table: 报价明细}}` 未渲染；关联 P1-01'
        text = self.report('P1', self.P1_ISSUE, evidence=evidence, verdict='结论：有条件通过。')
        self.assertEqual(v.validate_markdown(text, 'chapter')[0], [])
        text = self.report('P1', self.P1_ISSUE, evidence=evidence.replace('`', ''), verdict='结论：有条件通过。')
        self.assertTrue(any('未替换' in e for e in v.validate_markdown(text, 'chapter')[0]))

    def test_scope_cannot_carry_conclusion(self):
        text = self.report().replace('| 章节文字 |', '| 核对章节文字，未发现问题 |')
        self.assertTrue(any('检查范围混入' in e for e in v.validate_markdown(text, 'chapter')[0]))

    def test_no_artifact_is_invalid(self):
        text = self.report()
        self.args.document = self.args.pdf = None
        result, errors = v.report_payload(self.args, text)
        self.assertTrue(errors)
        self.assertEqual(result['status'], 'INVALID')
        self.assertFalse(result['whole_document_pass'])



if __name__ == '__main__':
    unittest.main()
