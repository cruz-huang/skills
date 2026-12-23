#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Regression tests for deterministic bid checker HTML rendering."""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SKILL_ROOT = Path(__file__).resolve().parents[1]
RENDERER = SKILL_ROOT / "scripts" / "render_html_report.py"
VALIDATOR = SKILL_ROOT / "scripts" / "validate_report.py"
TEMPLATE = SKILL_ROOT / "references" / "html-report-template.html"
FULL_SAMPLE = SKILL_ROOT / "examples" / "sample-v3-report.md"
SPOT_SAMPLE = SKILL_ROOT / "examples" / "minimal-one-issue-report.md"


def tag_block(text: str, tag: str) -> str:
    match = re.search(rf"(?is)<{tag}\b[^>]*>.*?</{tag}>", text)
    return match.group(0) if match else ""


def render(md: Path, output: Path, stage: str) -> None:
    subprocess.run(
        [
            sys.executable,
            str(RENDERER),
            "--md",
            str(md),
            "--html",
            str(output),
            "--stage",
            stage,
        ],
        check=True,
        capture_output=True,
        text=True, encoding="utf-8",
    )


class RenderHtmlReportTests(unittest.TestCase):
    def test_full_report_is_byte_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "first.html"
            second = Path(directory) / "second.html"
            render(FULL_SAMPLE, first, "sealed_final_review")
            render(FULL_SAMPLE, second, "sealed_final_review")
            self.assertEqual(first.read_bytes(), second.read_bytes())

            template = TEMPLATE.read_text(encoding="utf-8")
            output = first.read_text(encoding="utf-8")
            self.assertEqual(tag_block(template, "style"), tag_block(output, "style"))
            self.assertEqual(tag_block(template, "script"), tag_block(output, "script"))
            self.assertNotRegex(output, r"\{\{.*?\}\}")

    def test_accepted_risk_gets_own_section(self) -> None:
        md = SPOT_SAMPLE.read_text(encoding="utf-8")
        md = re.sub(r"(?s)### P1 重大风险.*?(?=## 下一步建议)", "", md)
        md = md.replace("结论：需处理 1 项 P1 后复查。当前存在 1 项 P1。", "结论：有条件通过。1 项风险已由用户接受。")
        md = md.replace("| P1 | ", "| 已接受 | ")
        accepted = (
            "## 已接受风险\n\n| 编号 | 检查ID | 位置 | 风险 | 接受人与日期 | 接受理由 | 仍需落实 |\n"
            "|---|---|---|---|---|---|---|\n"
            "| P1-01 | G01-03、G01-04、D02-06、D07-08、D11-07 | 售后承诺函 | 质保起算点两种口径 | 用户，2026-11-06 | 按现稿提交 | 合同谈判时统一 |\n\n"
        )
        md = md.replace("## 下一步建议", accepted + "## 下一步建议", 1)
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "accepted.md"
            source.write_text(md, encoding="utf-8")
            output_path = Path(directory) / "accepted.html"
            render(source, output_path, "spot")
            output = output_path.read_text(encoding="utf-8")
        self.assertIn('id="accepted-section"', output)
        self.assertIn('data-target="accepted-section"', output)
        self.assertIn("合同谈判时统一", output)
        self.assertIn("本范围可关闭，风险已接受", output)
        self.assertNotIn('id="p1-section"', output)
        self.assertRegex(output, r'<div class="metric clear"><b>0</b><span>P1 重大风险</span></div>')
        self.assertLess(output.index('id="accepted-section"'), output.index('id="next-section"'))

    def test_decision_card_follows_stage(self) -> None:
        md = SPOT_SAMPLE.read_text(encoding="utf-8")
        cases = {
            "chapter_review": ("合并判断", "需修改后合并"),
            "draft_review": ("定稿判断", "需补齐后再定稿"),
            "final_content_review": ("签章判断", "需修正后签章"),
            "sealed_final_review": ("提交判断", "需整改后提交"),
            "spot": ("复核判断", "需修改后复验"),
        }
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "stage.md"
            source.write_text(md, encoding="utf-8")
            for stage, (label, decision) in cases.items():
                with self.subTest(stage=stage):
                    output_path = Path(directory) / f"{stage}.html"
                    subprocess.run([sys.executable, str(RENDERER), "--md", str(source), "--html", str(output_path),
                                    "--stage", stage, "--no-validate"], check=True, capture_output=True, text=True, encoding="utf-8")
                    output = output_path.read_text(encoding="utf-8")
                    self.assertIn(f"<span>{label}</span>", output)
                    self.assertIn(f"<strong>{decision}</strong>", output)
                    if stage != "sealed_final_review":
                        self.assertNotIn("建议提交", output)

    def test_limited_item_is_not_presented_as_clear(self) -> None:
        md = SPOT_SAMPLE.read_text(encoding="utf-8")
        md = re.sub(r"(?s)### P1 重大风险.*?(?=## 下一步建议)", "", md)
        md = md.replace("结论：需处理 1 项 P1 后复查。当前存在 1 项 P1。", "结论：有条件通过。1 项检查受限未执行。")
        md = re.sub(r"\| P1 \| (G01-03) \|([^\n]*)\| [^|\n]+ \|\n", r"| 受限未执行 | \1 |\2| 未提供原件，无法比对 |\n", md, count=1)
        md = re.sub(r"\| P1 \|", "| 通过 |", md)
        md = re.sub(r"\| [^|\n]*；关联 P1-01 \|", "| 通过。 |", md)
        md = md.replace("1. 处理 P1-01：统一质保起算点。", "1. 取得原件后补做 G01-03 比对。")
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "limited.md"
            source.write_text(md, encoding="utf-8")
            output_path = Path(directory) / "limited.html"
            render(source, output_path, "spot")
            output = output_path.read_text(encoding="utf-8")
        self.assertIn("<strong>需修改后复验</strong>", output)
        self.assertIn("1项受限未执行", output)

    def p2_only_report(self, lead: str) -> str:
        """盖章版，只剩 1 项 P2，总论首句由参数给出。"""
        md = FULL_SAMPLE.read_text(encoding="utf-8")
        md = re.sub(r"(?s)### P1 重大风险.*?(?=### P2)", "", md)
        md = re.sub(r"\| P1 \|", "| 通过 |", md)
        md = re.sub(r"(?m)^(\| 通过 \|.*\|)[^|\n]*关联 P1-01[^|\n]*\|$", r"\1 已核对。 |", md)
        md = re.sub(r"(?m)^1\. 先处理 P1-01：.*$", "1. 先处理 P2-01。", md)
        section = re.search(r"(?ms)^## 总论与提交判断\n.*?(?=^## )", md).group(0)
        return md.replace(section, f"## 总论与提交判断\n\n{lead}当前存在 1 项 P2。\n\n")

    def test_first_screen_never_softens_the_verdict(self) -> None:
        cases = {
            "结论：不建议提交。": "不建议提交",
            "结论：有条件通过。": "需整改后提交",
            "结论：通过，建议提交。": "建议提交",
        }
        with tempfile.TemporaryDirectory() as directory:
            source, output_path = Path(directory) / "r.md", Path(directory) / "r.html"
            for lead, decision in cases.items():
                with self.subTest(lead=lead):
                    source.write_text(self.p2_only_report(lead), encoding="utf-8")
                    render(source, output_path, "sealed_final_review")
                    self.assertIn(f"<strong>{decision}</strong>", output_path.read_text(encoding="utf-8"))

    def test_unverified_group_is_not_shown_as_passed(self) -> None:
        sys.path.insert(0, str(RENDERER.parent))
        import render_html_report

        def summary(*states: str) -> tuple[str, str]:
            return render_html_report.status_summary([{"状态": state} for state in states])

        self.assertEqual(("yellow", "2项受限未执行"), summary("受限未执行", "受限", "通过"))
        self.assertEqual(("", "不适用"), summary("不适用", "不适用"))
        self.assertEqual(("green", "通过"), summary("通过", "不适用"))

    def test_strict_check_rejects_stale_or_edited_html(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source, output_path = Path(directory) / "r.md", Path(directory) / "r.html"
            md = self.p2_only_report("结论：不建议提交。")
            source.write_text(md, encoding="utf-8")
            render(source, output_path, "sealed_final_review")
            good = output_path.read_text(encoding="utf-8")
            suggestion = re.search(r'<span class="field-label suggest">建议</span>([^<]+)', good).group(1)

            def check() -> str:
                return subprocess.run(
                    [sys.executable, str(VALIDATOR), "--structure-only", "--strict", "--stage", "sealed_final_review", "--md", str(source)],
                    capture_output=True, text=True, encoding="utf-8",
                ).stdout

            self.assertIn("OK", check())
            source.write_text(md.replace(suggestion, "改用新的整改办法"), encoding="utf-8")
            stale = check()
            self.assertIn("指纹不符", stale)
            self.assertIn("“建议”和 Markdown 不一致", stale)
            source.write_text(md, encoding="utf-8")
            output_path.write_text(good.replace("<strong>不建议提交</strong>", "<strong>建议提交</strong>"), encoding="utf-8")
            self.assertIn("首屏判断和总论矛盾", check())

    def test_verdict_conflicting_with_ledger_fails(self) -> None:
        md = SPOT_SAMPLE.read_text(encoding="utf-8").replace("结论：需处理 1 项 P1 后复查。", "结论：通过，建议提交。")
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "conflict.md"
            source.write_text(md, encoding="utf-8")
            result = subprocess.run([sys.executable, str(RENDERER), "--md", str(source), "--html", str(Path(directory) / "x.html"),
                                     "--stage", "spot", "--no-validate"], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 1)
        self.assertIn("无保留通过", result.stderr)

    def test_tender_section_is_rendered(self) -> None:
        md = SPOT_SAMPLE.read_text(encoding="utf-8")
        tender = (
            "## TENDER-xx 项目特殊要求\n\n| 状态 | 检查ID | 检查项 | 招标或项目依据 | 检查动作 | 结果与证据 |\n"
            "|---|---|---|---|---|---|\n"
            "| 通过 | TENDER-01 | 本地驻场证明 | 招标文件物理页 18，第三章第 9 条 | 核对驻场承诺函和租赁合同。 | 通过。 |\n\n"
        )
        md = md.replace("## PRE 前置检查", tender + "## PRE 前置检查", 1) if "## PRE 前置检查" in md else md + "\n" + tender
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "tender.md"
            source.write_text(md, encoding="utf-8")
            output_path = Path(directory) / "tender.html"
            render(source, output_path, "spot")
            output = output_path.read_text(encoding="utf-8")
        self.assertIn('id="tender-section"', output)
        self.assertIn('data-target="tender-section"', output)
        self.assertIn("本地驻场证明（依据：招标文件物理页 18，第三章第 9 条）", output)

    def test_every_issue_section_title_says_current_issue(self) -> None:
        # 只有 P2 时问题区标题是“P2 一般优化”，校验器在 HTML 里找不到“当前问题”，误报缺章节。
        import importlib.util
        spec = importlib.util.spec_from_file_location("renderer", RENDERER)
        renderer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(renderer)
        row = {k: "x" for k in ("编号", "问题", "位置", "检查ID", "依据", "风险", "建议")}
        for level in ("P0", "P1", "P2"):
            self.assertIn("当前问题", renderer.render_issue_section(level, [row]))

    def test_extra_sections_are_kept(self) -> None:
        # 签章页清单、承诺完整性两张表在 HTML 里被丢掉，用户只能翻 Markdown。
        md = SPOT_SAMPLE.read_text(encoding="utf-8")
        extra = ("## 签章页清单\n\n| 页 | 内容 | 盖章/签字 |\n|---|---|---|\n| p63 | 售后服务响应承诺函 | 加盖公章（必须） |\n\n"
                 "## 承诺完整性\n\n全部已覆盖。\n\n")
        md = md.replace("## 下一步建议", extra + "## 下一步建议", 1)
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "extra.md"
            source.write_text(md, encoding="utf-8")
            output_path = Path(directory) / "extra.html"
            render(source, output_path, "spot")
            output = output_path.read_text(encoding="utf-8")
        self.assertIn('data-target="extra1-section"', output)
        self.assertIn("<td>售后服务响应承诺函</td>", output)
        self.assertIn("全部已覆盖。", output)

    def test_spot_report_removes_absent_sections_and_nav(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output_path = Path(directory) / "spot.html"
            render(SPOT_SAMPLE, output_path, "spot")
            output = output_path.read_text(encoding="utf-8")
            self.assertNotIn('id="p0-section"', output)
            self.assertNotIn('id="p2-section"', output)
            self.assertIn('id="p1-section"', output)
            self.assertRegex(output, r'<div class="metric clear"><b>0</b><span>P0 废标/阻断</span></div>')
            self.assertRegex(output, r'<div class="metric p1"><b>1</b><span>P1 重大风险</span></div>')
            self.assertRegex(output, r'<div class="metric clear"><b>0</b><span>P2 一般优化</span></div>')
            self.assertNotIn("查看证据", output)
            self.assertNotIn('id="tender-section"', output)
            self.assertNotIn("row-evidence", output)
            self.assertNotRegex(output, r"<strong>\s*(?:核验方式|本轮验收卡)\s*</strong>")
            self.assertIn("招标文件物理页 42", output)
            targets = set(re.findall(r'data-target="([^"]+)"', output))
            element_ids = set(re.findall(r'id="([^"]+)"', output))
            self.assertLessEqual(targets, element_ids)

    def test_validator_rejects_template_style_drift(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output_path = Path(directory) / "spot.html"
            render(SPOT_SAMPLE, output_path, "spot")
            output = output_path.read_text(encoding="utf-8")
            output_path.write_text(output.replace(":root {", ":root {\n      --test-drift: 1;", 1), encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    str(VALIDATOR),
                "--structure-only",
                    "--md",
                    str(SPOT_SAMPLE),
                    "--html",
                    str(output_path),
                    "--stage",
                    "spot",
                    "--strict",
                ],
                capture_output=True,
                text=True, encoding="utf-8",
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("HTML style 与黄金模板不一致", result.stdout + result.stderr)

    def run_validator(self, markdown: Path, stage: str = "spot", *extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                str(VALIDATOR),
                "--structure-only",
                "--md",
                str(markdown),
                "--stage",
                stage,
                "--strict",
                *extra,
            ],
            capture_output=True,
            text=True, encoding="utf-8",
        )

    def test_validator_rejects_internal_locator_as_only_basis(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            markdown = Path(directory) / "internal-only.md"
            text = SPOT_SAMPLE.read_text(encoding="utf-8").replace(
                "招标文件物理页 42，第五章“商务要求”表第 7 行“质保期”",
                "REQ-ID-007；block_id=12",
                1,
            )
            markdown.write_text(text, encoding="utf-8")
            result = self.run_validator(markdown)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("不能把 REQ-ID、block_id 或 body_index 作为唯一依据", result.stdout)

    def test_validator_rejects_issue_detail_without_conclusion(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            markdown = Path(directory) / "missing-conclusion.md"
            text = SPOT_SAMPLE.read_text(encoding="utf-8").replace(
                "商务响应、售后承诺函；质保起算点存在两种口径；关联 P1-01",
                "商务响应、售后承诺函；关联 P1-01",
                1,
            )
            markdown.write_text(text, encoding="utf-8")
            result = self.run_validator(markdown)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("位置；明确结论；关联 Pxx-xx", result.stdout)

    def test_validator_rejects_unresolved_placeholder_and_inexact_heading(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            markdown = Path(directory) / "placeholder.md"
            text = SPOT_SAMPLE.read_text(encoding="utf-8")
            text = text.replace("## 下一步建议", "## 下一步安排", 1) + "\n{{未替换字段}}\n"
            markdown.write_text(text, encoding="utf-8")
            result = self.run_validator(markdown)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("未替换", result.stdout)
            self.assertIn("缺少精确章节：下一步建议", result.stdout)

    def test_validator_rejects_tender_source_doubt_as_fidelity_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            markdown = Path(directory) / "source-doubt.md"
            text = SPOT_SAMPLE.read_text(encoding="utf-8")
            text = text.replace(
                "G01-03、G01-04、D02-06、D07-08、D11-07",
                "G04-05",
                1,
            ).replace(
                "质保起算点存在冲突",
                "招标原文疑似存在错别字",
                1,
            )
            markdown.write_text(text, encoding="utf-8")
            result = self.run_validator(markdown)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("原文一致时应通过并单列疑点", result.stdout)

    def test_full_report_requires_new_builtin_checks(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            markdown = Path(directory) / "missing-g05-07.md"
            rows = [
                line
                for line in FULL_SAMPLE.read_text(encoding="utf-8").splitlines()
                if "| G05-07 |" not in line
            ]
            markdown.write_text("\n".join(rows) + "\n", encoding="utf-8")
            result = self.run_validator(markdown, "sealed_final_review")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Markdown 缺少内置验收卡检查项：G05-07", result.stdout)







if __name__ == "__main__":
    unittest.main()
