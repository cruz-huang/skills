#!/usr/bin/env python3
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "parse_tender.py"
SPEC = importlib.util.spec_from_file_location("tender_parser", SCRIPT)
assert SPEC and SPEC.loader
PARSER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PARSER)

VALIDATOR_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "validate_parse.py"
VALIDATOR_SPEC = importlib.util.spec_from_file_location("tender_validator", VALIDATOR_SCRIPT)
assert VALIDATOR_SPEC and VALIDATOR_SPEC.loader
VALIDATOR = importlib.util.module_from_spec(VALIDATOR_SPEC)
VALIDATOR_SPEC.loader.exec_module(VALIDATOR)


class ParserRegressionTests(unittest.TestCase):
    def test_file_section_headings_are_document_structure(self) -> None:
        for heading in ("商务文件", "技术文件", "报价文件"):
            with self.subTest(heading=heading):
                category, risk, _, keywords = PARSER.requirement_category_from_text(heading)
                self.assertEqual("document_structure", category)
                self.assertEqual("high", risk)
                self.assertEqual(["section_heading"], keywords)

    def test_invoice_detail_table_is_qualification(self) -> None:
        block = {
            "header_text": (
                "发票号码 | 发票代码 | 开票日期（xxxx年xx月xx日或yyyymmdd） | "
                "价税合计 | 不含税金额 | 校验码 | 发票类型"
            ),
            "normalized_text": "",
        }
        self.assertEqual("qualification", PARSER.classify_table(block))

    def test_form_tables_are_format_requirements(self) -> None:
        for header in ("项目名称 | 投标总价（元） | 交货期 | 备注", "序号 | 招标文件条款 | 投标响应 | 偏离情况 | 证明材料位置"):
            with self.subTest(header=header):
                self.assertEqual("document_structure", PARSER.classify_table({"header_text": header, "normalized_text": header}))
        long_text = "文件若对于不可偏离条款有任何不满足将导致投标无效。报价单位中综合评分第一名者作为中标人 | |"
        self.assertNotEqual(
            "document_structure", PARSER.classify_table({"header_text": long_text, "normalized_text": long_text})
        )

    def test_money_units(self) -> None:
        for raw, expected in {
            "1.2亿元": 120_000_000,
            "人民币 1.2 亿元（含税）": 120_000_000,
            "1亿2000万元": 120_000_000,
            "800万元": 8_000_000,
            "3千万元": 30_000_000,
            "1,200,000.50元": 1_200_000.5,
            "1，200，000元整": 1_200_000,
            "￥80万": 800_000,
            "¥1,000,000.00": 1_000_000,
            "120（万元）": 1_200_000,
            "人民币壹佰万元整（¥1,000,000.00元）": 1_000_000,
            "（大写）壹佰万元整（小写：1000000元）": 1_000_000,
            "（大写）人民币壹佰万元整（小写）¥1000000": 1_000_000,
            "1000000元（大写：壹佰万元整）": 1_000_000,
            "壹佰贰拾万零伍佰元整": 1_200_500,
            "一亿二千万元": 120_000_000,
            "一亿零十万元": 100_100_000,
            "一万零十五元": 10_015,
            "壹佰万零拾伍元整": 1_000_015,
            "壹佰贰拾叁元肆角伍分": 123.45,
            "100万元（含13%增值税），超过限价的投标无效": 1_000_000,
            "1,234.56元，含税": 1234.56,
            "1,234.56万元，含税": 12_345_600,
            "500（单位：万元）": 5_000_000,
            "100万元人民币（大写：壹佰万元整）": 1_000_000,
            "壹仟零拾万元整": 10_100_000,
            "拾万元": 100_000,
            "壹佰零伍万元": 1_050_000,
            "壹拾万零柒仟元": 107_000,
            "壹亿零贰仟万元": 120_000_000,
            "100万元（包含增值税）": 1_000_000,
            "100万元（含各项税费）": 1_000_000,
            "100万元（含13%增值税）（大写：壹佰万元整）": 1_000_000,
            "100万元（含增值税）（大写：壹佰万元整）": 1_000_000,
            "壹佰万元整（小写：1,000,000.00）": 1_000_000,
            "100万元，含各项税费": 1_000_000,
            "100万元（不含13%增值税）（大写：壹佰万元整）": 1_000_000,
            "100万元（包含13%增值税）": 1_000_000,
            "100万元（不包含增值税）": 1_000_000,
            "100万元（不含各项税费）": 1_000_000,
            "100万元（包含增值税）（大写：壹佰万元整）": 1_000_000,
            "100万元（含增值税13%）（大写：壹佰万元整）": 1_000_000,
        }.items():
            with self.subTest(raw=raw):
                self.assertEqual(expected, PARSER.parse_money(raw))
        self.assertEqual(1_200_000, PARSER.parse_money("120", "万"))
        self.assertEqual(12_345_600, PARSER.parse_money("1,234.56，含税", "万"))

    def test_uncertain_money_is_never_guessed(self) -> None:
        for raw in ("1200", "100-200万元", "100万元-200万元", "100万美元", "50元/台", "1,2000元", "1亿2000", "投标总价的2%",
                    "1200（美元）", "1200（元/台）", "100万元（美元）", "100万元（每台）", "100万元、200万元", "1.200.50元", "100余万元",
                    "壹佰万元整（¥100,000.00）", "100000元（大写：壹佰万元整）", "一二万元", "1 200 000元",
                    "1000000元（大写：十万元整）", "100万元（元/台）", "100万元（人民币/年）", "壹佰万元整（¥1,000,000.00/年）",
                    "壹佰万元整（小写：100万元-200万元）", "壹佰万元、贰佰万元", "壹佰万元，贰佰万元", "人民币    元整", "百万元", "千万元",
                    "一万五元", "100万元，每台不超过5万元", "100万元，其中第一包40万元",
                    # 省了“元”的第二个金额、分包金额、大小写不一致
                    "壹佰万元、贰佰万", "100万元，其中第一包四十万", "100万元（含税）（大写：拾万）", "100万元人民币（大写：十万）",
                    # 数字和位之间插“零”，可能是漏字
                    "一零十万元", "壹零拾万元整", "一零百万元", "壹零佰万元整", "一零千元", "壹零仟元整",
                    # 同一种写法重复不算互证；第二个金额后面带“以上”“余”
                    "100万元，100万元", "壹佰万元，壹佰万元", "壹佰万元整（小写：100万以上）", "壹佰万元整（小写：100万余元）",
                    "100万元（usd）",
                    # 别处多出的“零”，可能是漏了“万”或数字
                    "壹仟零万元整", "壹佰万零元整", "拾零伍元整", "壹拾零伍元整", "壹佰零壹拾元整", "壹仟零伍佰元整",
                    "壹佰万元整（小写：100）", "100万元（含增值税）（大写：拾万元）", "100万元，分两包",
                    # 不拆词：可能是单包、子系统或分项各自的限价；拿不准的说明宁可多问
                    "100万元（本包含税）", "100万元（分包含税）", "100万元（本包装修工程）", "100万元（本包含增值税）",
                    "100万元（系统一）", "100万元（子系统一）", "50万元（各项）", "50万元，各项均不得超过",
                    "100万元（总价包干）", "100万元，超过最高限价一律作废标处理",
                    "100万元（包含）", "100万元（包含增值税）（大写：拾万元）"):
            with self.subTest(raw=raw):
                self.assertIsNone(PARSER.parse_money(raw))

    def test_budget_in_project_info(self) -> None:
        self.assertEqual(120_000_000, PARSER.extract_project_info("最高投标限价：1.2亿元。")["price_limit"])
        self.assertEqual(5_000_000, PARSER.extract_project_info("最高限价（万元）：500")["price_limit"])
        self.assertEqual(12_345_600, PARSER.extract_project_info("最高投标限价（万元）：1,234.56，含税")["price_limit"])
        self.assertEqual(5_000_000, PARSER.extract_project_info("最高限价（单位：人民币万元，含税）：500")["price_limit"])
        self.assertEqual(800_000, PARSER.extract_project_info("最高投标限价：\n人民币800000元")["price_limit"])
        for note in ("美元", "元/台", "万元/年", "%", "单价，元"):
            with self.subTest(note=note):
                info = PARSER.extract_project_info(f"最高投标限价（{note}）：1200")
                self.assertNotIn("price_limit", info)
                self.assertIn("1200", info["price_limit_text"])
        self.assertIn("1200", PARSER.extract_project_info("最高投标限价：\n1200")["price_limit_text"])
        clause = PARSER.extract_project_info("投标保证金：\n1. 投标人应在截止前提交。\n投标保证金（万元）：\n1、见公告")
        self.assertFalse([key for key in clause if key.startswith("bid_bond")])
        self.assertEqual(120_000_000, PARSER.extract_project_info("最高投标限价：\n一亿二千万元")["price_limit"])
        info = PARSER.extract_project_info("最高投标限价：1200\n投标保证金：详见第3章")
        self.assertNotIn("price_limit", info)
        self.assertIn("1200", info["price_limit_text"])
        self.assertNotIn("bid_bond_text", info)

    def test_chinese_amounts_round_trip(self) -> None:
        capital = str.maketrans("零一二三四五六七八九十百千", "零壹贰叁肆伍陆柒捌玖拾佰仟")
        numbers = [*range(1, 12_000, 7), *(10**k + d for k in range(2, 12) for d in (0, 1, 10, 15, 100, 1010, 10_000, 100_000))]
        for number in numbers:
            words = PARSER.integer_words(number)
            self.assertEqual(number, PARSER.parse_money(words + "元整"), words)
            self.assertEqual(number, PARSER.parse_money(words.translate(capital) + "元整"), words)

    def test_budget_and_price_limit_are_separate(self) -> None:
        info = PARSER.extract_project_info("预算金额：1000万元。\n最高投标限价：950万元。")
        self.assertEqual((10_000_000, 9_500_000), (info["budget"], info["price_limit"]))

    def test_conflicting_or_partly_unclear_amounts_go_to_review(self) -> None:
        for text in (
            "包1最高投标限价：500万元。\n包2最高投标限价：300万元。",
            "最高投标限价：500万元。\n最高投标限价：3000元/台。",
            "单价最高限价：500元。",
            "包1最高投标限价：500万元。\n包2最高投标限价：500万元。",
            "第一标段最高投标限价：500万元。\n第二标段最高投标限价：500万元。",
            "包A最高投标限价：500万元。\n包B最高投标限价：500万元。",
            "包件1最高投标限价：500万元。\n包件2最高投标限价：500万元。",
            "包1 最高投标限价：500万元。\n包2 最高投标限价：500万元。",
            # 包号单独占一行、罗马数字、字母数字混合，都算某一包的金额
            "包1\n最高投标限价：500万元。\n包2\n最高投标限价：500万元。",
            "第一标段\n最高投标限价：500万元。\n第二标段\n最高投标限价：500万元。",
            "第一包\n最高投标限价：500万元。",
            "II标段最高投标限价：500万元。\nIII标段最高投标限价：500万元。",
            "标段IV最高投标限价：500万元。",
            "包A1 最高投标限价：500万元。\n包A2 最高投标限价：500万元。",
            "A包最高投标限价：500万元。",
            # 全文有两个包号，哪怕金额前面没写
            "第一包：服务器。第二包：存储。\n最高投标限价：500万元。",
            "包号：1\n最高投标限价：500万元。\n包号：2\n最高投标限价：500万元。",
            "标段（一）\n最高投标限价：500万元。\n标段（二）\n最高投标限价：500万元。",
            "第一采购包\n最高投标限价：500万元。\n第二采购包\n最高投标限价：500万元。",
            "包1-1：服务器。\n最高投标限价：500万元。\n包1-2：存储。\n最高投标限价：500万元。",
            "本项目分为两个包：\n最高投标限价：500万元。",
            "标项一：服务器采购\n最高投标限价：500万元。\n标项二：存储采购\n最高投标限价：500万元。",
            "包组1：服务器采购\n最高投标限价：500万元。",
            "本项目分为两个包。\n最高投标限价：500万元。",
            "本项目共分3个分包。\n最高投标限价：500万元。",
            "分包编号：01\n最高投标限价：500万元。",
            "各包最高投标限价：500万元。",
            "分包保证金：5万元。\n最高投标限价：500万元。",
            "1包最高投标限价：500万元。\n2包最高投标限价：500万元。",
            "第 1 包\n最高投标限价：500万元。",
            "第 一 包 服务器\n最高投标限价：500万元。",
        ):
            with self.subTest(text=text):
                info = PARSER.extract_project_info(text)
                self.assertNotIn("price_limit", info)
                self.assertIn("500", info["price_limit_text"])
        # 说的是不分包、不得分包（转包），或“包”是计量单位、技术词，都不算分了包
        for text in ("第三章包括采购需求。最高投标限价：500万元。", "标段划分：本项目不划分标段\n最高投标限价：500万元。",
                     "是否划分标段：否\n最高投标限价：500万元。", "软件开发包 SDK 最高投标限价：500万元。",
                     "提供数据包1份。最高投标限价：500万元。", "总包（EPC）。最高投标限价：500万元。",
                     "本项目不划分标段\n1.最高投标限价：500万元。", "本项目禁止分包\n4.最高投标限价：500万元。",
                     "本项目（EPC包）最高投标限价：500万元。", "是否允许分包：否\n最高投标限价：500万元。",
                     "中标人不得将项目分包、转包。最高投标限价：500万元。", "打印纸 10包，抽纸 20包。最高投标限价：500万元。",
                     "本项目不分包。最高投标限价：500万元。", "合同包划分：不划分合同包\n最高投标限价：500万元。",
                     "本项目共分1个包。最高投标限价：500万元。", "本项目共分一个包。最高投标限价：500万元。",
                     "分包划分：本项目不划分分包\n最高投标限价：500万元。", "是否划分分包：否\n最高投标限价：500万元。", "复印纸每包500张。最高投标限价：500万元。",
                     "| 复印纸 | 10包 |\n最高投标限价：500万元。"):
            with self.subTest(text=text):
                self.assertEqual(5_000_000, PARSER.extract_project_info(text)["price_limit"])
        lots = PARSER.extract_project_info("第一包：服务器。\n最高投标限价：500万元。")
        self.assertIn("请按包核对", lots["price_limit_text"])
        self.assertNotIn("budget_text", lots)
        same = PARSER.extract_project_info("最高投标限价：500万元。\n最高限价（元）：5,000,000.00\n最高投标限价：人民币    元整")
        self.assertEqual(5_000_000, same["price_limit"])
        self.assertNotIn("price_limit", PARSER.extract_project_info("最高投标限价：人民币    元整"))

    def test_parsed_amount_still_asks_whether_it_covers_the_whole_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "招标.md"
            source.write_text("项目名称：示例项目\n\n最高投标限价：500万元。\n", encoding="utf-8")
            result = PARSER.parse_tender(source)[0]
        scope = [item for item in result["manual_review_queue"] if item["review_type"] == "money_scope"]
        self.assertEqual(1, len(scope))
        self.assertEqual("confirm", scope[0]["gate_level"])
        self.assertIn("5,000,000.00", scope[0]["reason"])
        self.assertTrue(result["quality_gate"]["requires_user_confirmation"])
        self.assertEqual(1, result["quality_gate"]["confirm_total"])
        question = "是全项目的还是某一包"
        self.assertIn(question, PARSER.generate_manual_review_markdown(result))
        self.assertIn(question, PARSER.generate_markdown_report(result))
        self.assertIn(question, PARSER.generate_html_report(result))
        html = PARSER.generate_html_report(result)
        self.assertIn("交接前确认", html)
        self.assertIn("<th>待确认问题</th>", html)
        self.assertIn("分了包的请按包分别记下金额", html)

    def test_uncertain_budget_reaches_the_review_queue(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "招标.md"
            source.write_text("项目名称：示例项目\n\n最高投标限价：1200\n", encoding="utf-8")
            result = PARSER.parse_tender(source)[0]
        self.assertTrue(any("1200" in str(item) and "最高限价" in str(item) for item in result["manual_review_queue"]))

    def test_output_never_overwrites_the_tender(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "parse_report.md"
            source.write_text("招标文件原文", encoding="utf-8")
            completed = subprocess.run(
                [sys.executable, "-B", str(SCRIPT), str(source), "--out-dir", tmp],
                capture_output=True, text=True, encoding="utf-8", check=False,
            )
            self.assertEqual(2, completed.returncode)
            self.assertEqual("招标文件原文", source.read_text(encoding="utf-8"))
            self.assertEqual([source], list(Path(tmp).iterdir()))

    def test_project_info_stops_at_sentence_end(self) -> None:
        info = PARSER.extract_project_info("投标截止时间：2026 年 3 月 20 日 9 时 30 分。逾期不予受理。\n最高投标限价：人民币 800000 元（含税）。")
        self.assertEqual("2026 年 3 月 20 日 9 时 30 分", info["deadline"])
        self.assertEqual(800000.0, info["price_limit"])

    def test_technical_units_are_not_scoring(self) -> None:
        examples = (
            "静置≥5秒静音，≥8分钟关机",
            "支持≥1024×600分辨率",
            "支持终端注册E.164分机号",
            "支持≥6个1080P会议同时64分屏",
        )
        for text in examples:
            with self.subTest(text=text):
                category, _, _, _ = PARSER.requirement_category_from_text(text)
                self.assertNotEqual("scoring", category)

    def test_lowest_price_evaluation_does_not_require_scoring_matrix(self) -> None:
        requirements = [
            {"category": "commercial", "text": "本次采用响应询比文件要求且经评审的价格最低原则。"},
        ]
        self.assertTrue(PARSER.uses_non_scored_evaluation(requirements))
        self.assertTrue(VALIDATOR.uses_non_scored_evaluation(requirements))

    def test_common_inquiry_fixed_format_titles_are_detected(self) -> None:
        titles = (
            "法定代表人（单位负责人）身份证明",
            "供应商承诺书",
            "制造商属性证明书",
            "商务偏离表",
            "技术偏离表",
            "报 价 单",
        )
        for title in titles:
            with self.subTest(title=title):
                self.assertIsNotNone(PARSER.fixed_format_match_reason(title))



def _write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _paragraph(index: int, text: str, **extra) -> dict:
    block = {
        "block_id": f"P{index:04d}",
        "type": "paragraph",
        "order": index,
        "text": text,
        "source": {"paragraph_index": index},
    }
    block.update(extra)
    return block


class RejectionAndSubstantiveClauseTests(unittest.TestCase):
    def test_statutory_rejection_wordings_are_rejection(self) -> None:
        examples = (
            "未按要求提交投标保证金的，其投标无效。",
            "评标委员会应当否决其投标。",
            "未通过符合性审查的，响应无效。",
            "超过上限价视为无效报价。",
            "投标文件未按要求密封的，招标人将拒收。",
            "逾期送达的投标文件，招标人不予受理。",
        )
        for text in examples:
            with self.subTest(text=text):
                category, _, _, _ = PARSER.requirement_category_from_text(text)
                self.assertEqual("rejection", category)
                self.assertEqual("废标/否决/无效投标", PARSER.fatal_type({"category": category, "text": text}))

    def test_contract_goods_rejection_is_not_bid_rejection(self) -> None:
        for text in ("检测结果不符合约定标准的，甲方有权单方整批拒收。", "逾期提出的质疑不予受理。"):
            with self.subTest(text=text):
                category, _, _, _ = PARSER.requirement_category_from_text(text)
                self.assertNotEqual("rejection", category)

    def test_star_clause_is_fatal_in_any_category(self) -> None:
        for category in ("technical", "commercial", "bill_of_quantities", "qualification"):
            with self.subTest(category=category):
                req = {"category": category, "text": "★整机性能：CPU主频≥2.6GHz"}
                self.assertEqual("★实质性条款", PARSER.fatal_type(req))

    def test_star_row_and_cell_are_listed_once(self) -> None:
        row_ref = {"block_id": "T0002", "block_type": "table", "row": 2, "col": 1}
        cell_ref = {"block_id": "T0002", "block_type": "table", "row": 2, "col": 2}
        requirements = [
            {"requirement_id": "REQ-0001", "category": "technical", "text": "1 | ★整机性能 | 2", "source_refs": [row_ref]},
            {"requirement_id": "REQ-0002", "category": "technical", "text": "★整机性能", "source_refs": [cell_ref]},
        ]
        checklist = PARSER.build_fatal_checklist(requirements)
        self.assertEqual(["REQ-0001"], [item["requirement_id"] for item in checklist])


class ScoringMatrixTests(unittest.TestCase):
    @staticmethod
    def _table(rows: list[list[str]]) -> dict:
        cells = [
            [{"row": r, "col": c, "text": text, "grid_span": 1, "v_merge": None} for c, text in enumerate(row, 1)]
            for r, row in enumerate(rows, 1)
        ]
        row_texts = [" | ".join(row) for row in rows]
        return {
            "block_id": "T0001",
            "type": "table",
            "order": 1,
            "text": "\n".join(row_texts),
            "normalized_text": " ".join(row_texts),
            "header_text": row_texts[0],
            "row_count": len(rows),
            "col_count": len(rows[0]),
            "rows": cells,
            "source": {"table_index": 1},
        }

    def _matrix(self, rows: list[list[str]]) -> dict:
        requirements = PARSER.extract_requirements([self._table(rows)])
        return PARSER.build_scoring_matrix(requirements)

    def test_serial_column_is_not_the_score(self) -> None:
        matrix = self._matrix(
            [
                ["序号", "评分项目", "分值", "评分细则"],
                ["1", "企业业绩", "10", "每提供1个同类业绩得2分，最高得10分"],
                ["2", "技术方案", "60", "方案完整合理得41-60分"],
                ["3", "报价", "30", "按最低价为基准价计算"],
            ]
        )
        self.assertEqual([10.0, 60.0, 30.0], [item["max_score"] for item in matrix["items"]])
        self.assertEqual(["企业业绩", "技术方案", "报价"], [item["item_name"] for item in matrix["items"]])
        self.assertEqual("match", matrix["total_score_check"]["status"])

    def test_serial_column_without_header_or_score_column(self) -> None:
        matrix = self._matrix(
            [
                ["", "评分项目", "评分细则"],
                ["1", "企业业绩（10分）", "每提供1个同类业绩得2分，最高得10分"],
                ["2", "技术方案（60分）", "优得41-60分；良得21-40分"],
                ["3", "报价（30分）", "按最低价为基准价计算"],
            ]
        )
        self.assertEqual([10.0, 60.0, 30.0], [item["max_score"] for item in matrix["items"]])

    def test_tier_rows_merge_into_previous_item(self) -> None:
        matrix = self._matrix(
            [
                ["序号", "评分项目", "分值", "评分细则"],
                ["1", "技术方案", "60", "评审为优：得41-60分"],
                ["", "", "", "评审为良：得21-40分"],
                ["", "", "", "评审为差：得0-20分"],
                ["2", "报价", "40", "按最低价为基准价计算"],
            ]
        )
        self.assertEqual([60.0, 40.0], [item["max_score"] for item in matrix["items"]])
        self.assertIn("评审为差", matrix["items"][0]["criteria"])

    def test_group_title_row_is_not_an_item(self) -> None:
        matrix = self._matrix(
            [
                ["序号", "评分项目", "分值", "评分细则"],
                ["商务部分（40分）", "", "", ""],
                ["1", "企业业绩", "40", "每个得10分，最高得40分"],
                ["技术部分（60分）", "", "", ""],
                ["2", "技术方案", "60", "优得60分"],
            ]
        )
        self.assertEqual(100.0, matrix["total_score"])
        self.assertEqual(2, len(matrix["group_rows"]))

    def test_score_from_text_prefers_cap_over_first_number(self) -> None:
        self.assertEqual(10.0, PARSER.score_from_text("每提供1个同类业绩得2分，最高得10分"))
        self.assertEqual(60.0, PARSER.score_from_text("优得41-60分；良得21-40分；差得0-20分"))
        self.assertIsNone(PARSER.score_from_text("静置≥8分钟关机"))

    def test_total_not_100_blocks_gate(self) -> None:
        matrix = self._matrix(
            [
                ["序号", "评分项目", "分值", "评分细则"],
                ["1", "企业业绩", "10", "最高得10分"],
                ["2", "技术方案", "60", "优得60分"],
            ]
        )
        self.assertEqual("mismatch", matrix["total_score_check"]["status"])
        security = PARSER.detect_prompt_injection([])
        queue = PARSER.build_manual_review_queue([], {}, matrix, security)
        self.assertIn("scoring_total_mismatch", [item["review_type"] for item in queue])
        gate = PARSER.build_quality_gate([], {"total_blocks": 1}, [], matrix, queue, security)
        self.assertEqual("blocked", gate["status"])
        self.assertTrue(any("不等于 100 分" in blocker for blocker in gate["hard_blockers"]))


class MaterialChecklistTests(unittest.TestCase):
    def _names(self, text: str, category: str = "scoring") -> list[str]:
        requirements = [{"requirement_id": "REQ-0001", "category": category, "text": text, "source_refs": []}]
        return [row["name"] for row in PARSER.build_material_checklist(requirements, {"items": []})]

    def test_no_material_is_invented(self) -> None:
        names = self._names("投标人拟派项目团队人员具有高级工程师证书、PMP 证书的，须提供人员证书复印件和近 6 个月社保缴纳证明。")
        joined = " ".join(names)
        for phantom in ("HCIP", "信息系统项目管理师", "人工智能", "个税"):
            self.assertNotIn(phantom, joined)
        self.assertIn("高级工程师证书", names)
        self.assertIn("近 6 个月社保缴纳证明", names)

    def test_generic_certificate_copy_does_not_add_fixed_list(self) -> None:
        names = self._names("投标人具有安全生产许可证的得 2 分，须提供资质证书复印件。")
        joined = " ".join(names)
        for phantom in ("ISO9001", "ISO14001", "ISO45001", "电子与智能化"):
            self.assertNotIn(phantom, joined)
        self.assertIn("安全生产许可证", names)

    def test_requirement_keeps_original_wording(self) -> None:
        text = "投标人须提供近 6 个月社保缴纳证明。"
        requirements = [{"requirement_id": "REQ-0001", "category": "qualification", "text": text, "source_refs": []}]
        rows = PARSER.build_material_checklist(requirements, {"items": []})
        self.assertEqual([text], [row["requirement"] for row in rows])

    def test_contract_clause_about_patent_is_not_a_material(self) -> None:
        self.assertEqual([], self._names("因专利、著作权侵权产生的责任由乙方承担。", "commercial"))

    def test_republic_is_not_split(self) -> None:
        names = self._names("须提供中华人民共和国居民身份证复印件。", "qualification")
        self.assertEqual(["中华人民共和国居民身份证复印件"], names)

    def test_material_merge_does_not_mutate_requirement_refs(self) -> None:
        refs_a = [{"block_id": "P0001"}]
        requirements = [
            {"requirement_id": "REQ-0001", "category": "qualification", "text": "须提供营业执照复印件。", "source_refs": refs_a},
            {"requirement_id": "REQ-0002", "category": "qualification", "text": "须提供营业执照扫描件。", "source_refs": [{"block_id": "P0002"}]},
        ]
        rows = PARSER.build_material_checklist(requirements, {"items": []})
        self.assertEqual(1, len(rows))
        self.assertEqual([{"block_id": "P0001"}], refs_a)


class FixedFormatTests(unittest.TestCase):
    def _blocks(self) -> list[dict]:
        texts = [
            ("第六章 投标文件格式", {"raw_text": "第六章 投标文件格式\t30"}),  # 目录行
            ("第一章 投标人须知", {}),
            ("投标文件应按第六章投标文件格式编制。", {}),
            ("第六章 投标文件格式", {}),
            ("授权委托书", {"layout": {"alignment": "center"}}),
            ("本人 （姓名）系 （投标人名称）的法定代表人。", {"raw_text": "本人________（姓名）系________（投标人名称）的法定代表人。"}),
            ("投标人： （盖单位章）", {"layout": {"blank_before": 2}}),
            ("日期： 年 月 日", {}),
            ("售后服务承诺函", {}),
            ("格式自拟。", {}),
            ("第七章 合同条款", {}),
            ("乙方提交的投标文件须符合第六章投标文件格式的约定。", {}),
            ("甲方（盖章）：", {}),
        ]
        return [_paragraph(index, text, **extra) for index, (text, extra) in enumerate(texts, 1)]

    def test_chapter_start_ignores_toc_and_cross_references(self) -> None:
        blocks = self._blocks()
        self.assertEqual(4, PARSER.find_format_section_start(blocks))
        self.assertEqual(11, PARSER.find_format_section_end(blocks, 4))

    def test_template_body_is_captured_with_blanks(self) -> None:
        doc = PARSER.build_fixed_formats_doc(Path("demo.docx"), "0" * 64, self._blocks())
        self.assertTrue(doc["format_section_detected"])
        titles = [item["title"] for item in doc["items"]]
        self.assertEqual(["授权委托书", "售后服务承诺函"], titles)
        letter = doc["items"][0]
        self.assertEqual(["P0006", "P0007", "P0008"], letter["body_block_ids"])
        self.assertIn("________", letter["body"][0]["text"])
        notes = " ".join(letter["format_notes"])
        self.assertIn("2 处下划线填空", notes)
        self.assertIn("2 个空段", notes)
        self.assertEqual("self_defined_format", doc["items"][1]["format_type"])

    def test_contract_signature_after_chapter_is_out_of_scope(self) -> None:
        doc = PARSER.build_fixed_formats_doc(Path("demo.docx"), "0" * 64, self._blocks())
        body_ids = [block_id for item in doc["items"] for block_id in item.get("body_block_ids", [])]
        self.assertNotIn("P0013", body_ids)

    def test_missing_chapter_is_flagged(self) -> None:
        blocks = [_paragraph(1, "附表1："), _paragraph(2, "法定代表人资格证明书"), _paragraph(3, "单位名称：")]
        doc = PARSER.build_fixed_formats_doc(Path("demo.docx"), "0" * 64, blocks)
        self.assertFalse(doc["format_section_detected"])
        self.assertEqual(["附表1： 法定代表人资格证明书"], [item["title"] for item in doc["items"]])
        self.assertTrue(doc["warnings"])


@unittest.skipUnless(importlib.util.find_spec("docx"), "需要 python-docx")
class DocxExtractionTests(unittest.TestCase):
    def test_cell_paragraphs_blank_lines_and_underlined_blanks(self) -> None:
        from docx import Document

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "demo.docx"
            document = Document()
            paragraph = document.add_paragraph("本人")
            paragraph.add_run("        ").font.underline = True
            paragraph.add_run("为我方代理人。")
            document.add_paragraph("")
            document.add_paragraph("投标人：（盖单位章）")
            table = document.add_table(rows=1, cols=1)
            cell = table.cell(0, 0)
            cell.text = "每个得2分"
            cell.add_paragraph("最高得10分")
            document.save(str(path))
            blocks = PARSER.extract_docx_blocks(path)["blocks"]
        self.assertEqual("本人________为我方代理人。", blocks[0]["raw_text"])
        self.assertEqual(1, blocks[1]["layout"]["blank_before"])
        self.assertEqual("每个得2分\n最高得10分", blocks[2]["rows"][0][0]["text"])


@unittest.skipUnless(
    importlib.util.find_spec("pdfplumber") and importlib.util.find_spec("reportlab"), "需要 pdfplumber 和 reportlab"
)
class PdfExtractionTests(unittest.TestCase):
    def _make_pdf(self, path: Path) -> None:
        from reportlab.lib.pagesizes import A4
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle
        from reportlab.lib.styles import getSampleStyleSheet

        style = getSampleStyleSheet()["Normal"]
        table = Table([["No", "Item", "Score"], ["1", "UNIQUECELLALPHA", "40"], ["2", "UNIQUECELLBETA", "60"]])
        table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, (0, 0, 0))]))
        SimpleDocTemplate(str(path), pagesize=A4).build(
            [Paragraph("Text before the table.", style), table, Paragraph("Text after the table.", style)]
        )

    def test_table_text_is_not_repeated_as_paragraphs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "demo.pdf"
            self._make_pdf(path)
            extracted = PARSER.extract_pdf_blocks(path)
        blocks = extracted["blocks"]
        self.assertEqual(["paragraph", "table", "paragraph"], [block["type"] for block in blocks])
        paragraph_text = " ".join(block["text"] for block in blocks if block["type"] == "paragraph")
        self.assertNotIn("UNIQUECELLALPHA", paragraph_text)
        self.assertEqual(1, extracted["extract_stats"]["page_count"])
        self.assertEqual([], extracted["extract_stats"]["low_text_pages"])

    def test_text_beside_a_table_is_kept(self) -> None:
        from reportlab.pdfgen import canvas

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "side.pdf"
            page = canvas.Canvas(str(path), pagesize=(600, 400))
            page.drawString(50, 370, "ABOVE")
            page.grid([50, 150, 250], [200, 250, 300])
            page.drawString(60, 270, "CELLONE")
            page.drawString(160, 220, "CELLTWO")
            page.drawString(330, 250, "SIDETEXT")
            page.drawString(50, 100, "BELOW")
            page.save()
            blocks = PARSER.extract_pdf_blocks(path)["blocks"]
        self.assertEqual(["paragraph", "table", "paragraph", "paragraph"], [block["type"] for block in blocks])
        whole = "\n".join(block["text"] for block in blocks)
        for word in ("ABOVE", "CELLONE", "CELLTWO", "SIDETEXT", "BELOW"):
            self.assertEqual(1, whole.count(word), word)

    def test_pdf_gate_never_plain_pass_and_flags_scanned_pages(self) -> None:
        security = PARSER.detect_prompt_injection([])
        requirements = [
            {"category": category, "text": "示例"}
            for category in ("rejection", "qualification", "scoring", "technical", "document_structure", "signature_seal")
        ]
        matrix = {"items": [], "total_score_check": {"status": "not_applicable"}}
        coverage = {"total_blocks": 10}
        docx_gate = PARSER.build_quality_gate(requirements, coverage, [], matrix, [], security, "docx", {})
        self.assertEqual("pass", docx_gate["status"])
        pdf_gate = PARSER.build_quality_gate(
            requirements, coverage, [], matrix, [], security, "pdf", {"page_count": 4, "low_text_pages": []}
        )
        self.assertEqual("pass_with_soft_review", pdf_gate["status"])
        scanned_gate = PARSER.build_quality_gate(
            requirements, coverage, [], matrix, [], security, "pdf", {"page_count": 4, "low_text_pages": [1, 2, 3]}
        )
        self.assertEqual("blocked", scanned_gate["status"])


class ValidatorGateTests(unittest.TestCase):
    def test_fixture_end_to_end_contract(self) -> None:
        fixture = Path(__file__).resolve().parent / "fixtures" / "known-pitfalls.md"
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            completed = subprocess.run(
                [sys.executable, "-B", str(SCRIPT), str(fixture), "--out-dir", str(out_dir)],
                capture_output=True,
                text=True, encoding="utf-8",
                check=False,
            )
            self.assertEqual(0, completed.returncode, completed.stderr)
            materials = json.loads((out_dir / "material_checklist.json").read_text(encoding="utf-8"))
            scoring = json.loads((out_dir / "scoring_matrix.json").read_text(encoding="utf-8"))
            fixed = json.loads((out_dir / "fixed_formats.json").read_text(encoding="utf-8"))
            result = json.loads((out_dir / "parse_result.json").read_text(encoding="utf-8"))
        names = " ".join(item["material_name"] for item in materials["items"])
        for phantom in ("HCIP", "信息系统项目管理师", "ISO45001", "电子与智能化"):
            self.assertNotIn(phantom, names)
        # 样例只有 1 条带分值的评分项，合计不是 100 分，必须阻断而不是放行。
        self.assertEqual("mismatch", scoring["total_score_check"]["status"])
        self.assertEqual("blocked", result["quality_gate"]["status"])
        by_title = {item["title"]: item for item in fixed["items"]}
        self.assertIn("授权委托书", by_title)
        self.assertTrue(by_title["授权委托书"]["body_block_ids"])
        self.assertEqual("self_defined_format", by_title["产品交货期承诺函"]["format_type"])


class TimelineTests(unittest.TestCase):
    def _items(self, text: str) -> list[tuple[str, str]]:
        category, risk, title, keywords = PARSER.requirement_category_from_text(text)
        self.assertIsNotNone(category, f"整条漏抓：{text}")
        requirements = [{"requirement_id": "REQ-0001", "category": category, "text": text, "source_refs": []}]
        doc = PARSER.build_timeline_matrix_doc(Path("demo.docx"), "0" * 64, requirements)
        return [(item["timeline_type"], item["value"]) for item in doc["items"]]

    def test_plain_time_clauses_are_not_missed(self) -> None:
        cases = {
            "安装调试：到货后 10 天内完成安装调试。": [("installation_commissioning", "10 天")],
            "投标有效期为投标截止之日起 90 日。": [("bid_validity", "90 日")],
            "安装调试完成后稳定试运行 1 个月。": [("trial_run", "1 个月")],
            "投标截止时间：2026 年 3 月 20 日 9 时 30 分。": [("deadline", "2026 年 3 月 20 日")],
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(expected, self._items(text))

    def test_warranty_from_acceptance_keeps_its_own_type(self) -> None:
        self.assertEqual(
            [("warranty_start", "12个月"), ("warranty_period", "12个月")],
            self._items("质保期：自交付验收合格之日起十二（12）个月。"),
        )

    def test_trigger_only_clause_is_kept(self) -> None:
        self.assertEqual([("acceptance", "24个月")], self._items("通过验收之日起24个月"))

    def test_payment_ratio_is_captured_but_penalty_is_not(self) -> None:
        self.assertIn(("payment", "30%、70%"), self._items("付款方式：合同签订后支付合同金额的30%，验收后支付70%。"))
        self.assertNotIn("payment", [kind for kind, _ in self._items("逾期交货的，乙方按合同金额的 5% 支付违约金，款项于 3 日内付清。") if _ == "5%"])


class DemoTenderTests(unittest.TestCase):
    """自带的虚构示例必须从头到尾跑通。"""

    DEMO = Path(__file__).resolve().parents[1] / "examples" / "demo-tender.docx"

    @unittest.skipUnless(importlib.util.find_spec("docx"), "需要 python-docx")
    def test_demo_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            parsed = subprocess.run(
                [sys.executable, "-B", str(SCRIPT), str(self.DEMO), "--out-dir", tmp],
                capture_output=True, text=True, encoding="utf-8", check=False,
            )
            self.assertEqual(0, parsed.returncode, parsed.stderr)
            checked = subprocess.run(
                [sys.executable, "-B", str(VALIDATOR_SCRIPT), "--out-dir", tmp, "--source", str(self.DEMO)],
                capture_output=True, text=True, encoding="utf-8", check=False,
            )
            self.assertEqual(0, checked.returncode, checked.stdout + checked.stderr)
            for name in ("parse_report.html", "parse_report.md", "fixed_formats.md", "manual_review_queue.md"):
                # 这些文件常被转发，不能带出本机目录。
                self.assertNotIn(str(self.DEMO.parent), (Path(tmp) / name).read_text(encoding="utf-8"), name)
            result = json.loads((Path(tmp) / "parse_result.json").read_text(encoding="utf-8"))
            fatal = json.loads((Path(tmp) / "fatal_checklist.json").read_text(encoding="utf-8"))["items"]
            materials = json.loads((Path(tmp) / "material_checklist.json").read_text(encoding="utf-8"))["items"]
        # “满分 100 分”是总分说明；开标一览表是报价格式；货物和参数写在同一张表里也不该拦。
        self.assertEqual(100.0, result["scoring_matrix"]["total_score"])
        self.assertEqual(5, len(result["scoring_matrix"]["items"]))
        self.assertEqual("pass_with_soft_review", result["quality_gate"]["status"])
        gates = [item["fatal_type"] for item in fatal if "业绩" in item["text"] or "证明材料位置" in item["text"]]
        self.assertNotIn("资格门槛", gates)
        names = [item["material_name"] for item in materials]
        self.assertIn("PMP 证书", names)
        self.assertIn("制造商出具的原厂授权书", names)


if __name__ == "__main__":
    unittest.main()
