#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate bid-document-checker Markdown/HTML reports.

This script is intentionally conservative. It checks structure and consistency;
it does not re-run bid compliance review.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from html import unescape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_guard import ensure_safe_outputs  # noqa: E402


REQUIRED_GROUPS = [
    "PRE",
    "G01",
    "G02",
    "G03",
    "G04",
    "G05",
    "G06",
    "D00",
    "D01",
    "D02",
    "D03",
    "D04",
    "D05",
    "D06",
    "D07",
    "D08",
    "D09",
    "D10",
    "D11",
]

REQUIRED_SECTIONS = {
    "报告信息": r"(?m)^##\s+报告信息\s*$",
    "总论与提交判断": r"(?m)^##\s+总论与提交判断\s*$",
    "当前问题": r"(?m)^##\s+当前问题\s*$",
    "下一步建议": r"(?m)^##\s+下一步建议\s*$",
}

FULL_STAGES = {
    "full",
    "draft",
    "final",
    "sealed",
    "draft_review",
    "final_content_review",
    "sealed_final_review",
}

REQUIRED_DETAIL_FIELDS = [
    "状态",
    "检查范围",
    "结果与证据",
]

FORBIDDEN_PATTERNS = [
    (re.compile(r"综合评分\s*[:：]?\s*\d+"), "不得输出模拟综合评分"),
    (re.compile(r"预计得分\s*[:：]?\s*\d+"), "不得输出预计得分"),
    (re.compile(r"可得\s*\d+\s*分"), "不得输出无依据可得分"),
]

CHECK_ID_RE = re.compile(r"\b(?:PRE|G\d{2}|D\d{2}|TENDER|PX)-\d{2,4}\b")
ISSUE_ID_RE = re.compile(r"\bP[012]-\d{2,4}\b")
ISSUE_LEVELS = ("P0", "P1", "P2")
SCOPE_EVIDENCE_RE = re.compile(
    r"(?:物理页|PDF\s*页|页脚页码)\s*\d|"
    r"第\s*\d+\s*页|(?:^|[；;，,\s])页\s*\d+"
)
SCOPE_FINDING_RE = re.compile(r"触发证据|详见当前问题清单|未发现|均已|均满足|均一致|已闭环")
UNRESOLVED_PLACEHOLDER_RE = re.compile(r"\{\{[^{}\n]+\}\}")
# 报告引用被检文件里残留的占位符时用反引号包住，不算报告自身未替换。
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
LIMITED_BASIS_RE = re.compile(r"物理页[^，。；;]*受限|受限[^，。；;]*物理页")
SEALED_STAGES = {"sealed", "sealed_final_review"}
# 总论首句的结论词。先认否定，再认有条件，最后认通过。
NEGATIVE_VERDICT_RE = re.compile(r"不通过|不建议(?:进入)?(?:提交|合并|定稿|签章)|不可提交|框架需返工|本范围不通过")
CONDITIONAL_VERDICT_RE = re.compile(r"有条件通过|需(?:处理|整改|修改|补齐|修正|复查|复验)|处理后|修改后|整改后|补齐后|修正后")
PASS_VERDICT_RE = re.compile(r"通过|建议提交|可提交|可进入|可关闭")
INTERNAL_SOURCE_RE = re.compile(r"\bREQ(?:-ID)?[-_:]?[A-Za-z0-9_.-]*\b|block_id|body_index", re.I)
PHYSICAL_SOURCE_RE = re.compile(r"(?:招标文件\s*)?(?:物理页|PDF\s*页)\s*\d+|招标文件第\s*\d+\s*页")
VISIBLE_SOURCE_RE = re.compile(
    r"第[一二三四五六七八九十百千0-9]+\s*(?:章|节|条|款)|"
    r"(?:章节|条款|附表|表名|表\s*第?\s*\d+)|"
    r"[“「][^”」]{2,}[”」]"
)
SKILL_BASIS_RE = re.compile(r"本\s*(?:Skill|技能)\s*验收卡\s*(?:PRE|G\d{2}|D\d{2})-\d{2}", re.I)
SOURCE_DOUBT_RE = re.compile(r"(?:招标原文|原模板).*(?:疑似|疑点|错误|错别字|有误)")
MAX_SCOPE_LENGTH = 120
VALIDATOR_VERSION = "3.4.0"
ACCEPTED_FIELDS = ("编号", "检查ID", "位置", "风险", "接受人与日期", "接受理由", "仍需落实")


def read_text(path: str | None) -> str:
    if not path:
        return ""
    return Path(path).read_text(encoding="utf-8")


def html_to_text(html: str) -> str:
    text = re.sub(r"(?is)<script.*?</script>", " ", html)
    text = re.sub(r"(?is)<style.*?</style>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = unescape(text)
    return re.sub(r"\s+", " ", text)


def strip_inline_code(text: str) -> str:
    return INLINE_CODE_RE.sub(" ", text)


def conclusion_lead(md: str) -> str:
    """总论与提交判断下的第一段，去掉粗体标记。"""
    block = section_after_heading(md, "总论与提交判断")
    paragraphs = [line.strip() for line in block.splitlines()[1:] if line.strip() and not line.lstrip().startswith("<!--")]
    return re.sub(r"\*\*(.*?)\*\*", r"\1", paragraphs[0]) if paragraphs else ""


def parse_verdict(lead: str) -> str | None:
    """从总论首句取结论：negative / conditional / pass；认不出返回 None。只看第一句。"""
    first = re.split(r"[。！？\n]", re.sub(r"^\s*结论\s*[:：]\s*", "", lead), maxsplit=1)[0]
    if NEGATIVE_VERDICT_RE.search(first):
        return "negative"
    if CONDITIONAL_VERDICT_RE.search(first):
        return "conditional"
    if PASS_VERDICT_RE.search(first):
        return "pass"
    return None


def validate_verdict(md: str, errors: list[str]) -> None:
    """总论结论必须和当前问题台账、受限项对得上。"""
    lead = conclusion_lead(md)
    if not lead:
        return
    verdict = parse_verdict(lead)
    if verdict is None:
        add_error(errors, "总论首句必须写明结论：通过、有条件通过、不通过或阶段对应说法")
        return
    levels = issue_ids_by_level(current_issue_section(md))
    limited = any(
        record.get("状态", "") in LIMITED_STATES for record in markdown_detail_records(md)
    )
    if levels["P0"] and verdict != "negative":
        add_error(errors, "存在 P0 时总论结论必须是不通过或不建议提交")
    elif levels["P1"] and verdict == "pass":
        add_error(errors, "存在未关闭 P1 时总论结论不能是无保留通过")
    elif limited and verdict == "pass":
        add_error(errors, "存在受限未执行项时总论结论不能是无保留通过")


# 首屏判断卡按阶段说话：标签、可进入、需修改、不建议。与 html-report-stage-profiles.md 一致。
STAGE_DECISIONS = {
    "chapter_review": ("合并判断", "可进入合并", "需修改后合并", "不建议合并"),
    "draft_review": ("定稿判断", "可进入定稿", "需补齐后再定稿", "不建议进入定稿"),
    "final_content_review": ("签章判断", "可进入签章", "需修正后签章", "不建议签章"),
    "sealed_final_review": ("提交判断", "建议提交", "需整改后提交", "不建议提交"),
    "spot": ("复核判断", "本范围可关闭", "需修改后复验", "本范围不通过"),
}
LIMITED_STATES = {"受限", "受限未执行", "未执行"}


def decision_level(verdict: str, counts: dict[str, int], limited: int, accepted: int) -> str:
    """首屏判断的级别。以总论结论为底，问题数量和受限项只能收紧，不能放宽。

    “有条件通过”的条件就是用户已接受的风险、没有别的未关闭事项时，按可进入写，另注明风险已接受。
    """
    if verdict == "negative" or counts["P0"]:
        return "negative"
    if counts["P1"] or limited:
        return "conditional"
    if verdict == "conditional" and not accepted:
        return "conditional"
    return "pass"


def stage_decision(stage: str, verdict: str, counts: dict[str, int], limited: int, accepted: int) -> tuple[str, str, str]:
    """返回（判断标签，判断结论，说明）。渲染和校验共用这一份。"""
    label, positive, conditional, negative = STAGE_DECISIONS[stage]
    level = decision_level(verdict, counts, limited, accepted)
    if level == "negative":
        return label, negative, "P0未清零，先完成阻断整改" if counts["P0"] else "原因见总论，处理后再复查"
    if level == "conditional":
        if counts["P1"]:
            return label, conditional, "关闭P1并完成窄复查"
        if limited:
            return label, conditional, f"{limited}项受限未执行，补齐核验后再判断"
        return label, conditional, "条件见总论，满足后再复查"
    if accepted:
        return label, f"{positive}，风险已接受", f"{accepted}项风险由用户接受，仍需落实"
    if counts["P2"]:
        return label, positive, f"{counts['P2']}项P2建议处理"
    return label, positive, "按当前检查范围未发现阻断"


def markdown_digest(md: str) -> str:
    """源 Markdown 的指纹。按读入后的文字算，换行符写法不同不影响。"""
    return hashlib.sha256(md.encode("utf-8")).hexdigest()


def validate_html_decision(md: str, html: str, errors: list[str]) -> None:
    """首屏判断卡必须和总论、问题清单得出同一个结论。"""
    card = re.search(
        r'(?s)<div class="decision-card[^"]*">\s*<span>([^<]*)</span>\s*<strong>([^<]*)</strong>', html
    )
    verdict = parse_verdict(conclusion_lead(md))
    if verdict is None:
        return  # validate_verdict 已报错
    if not card:
        add_error(errors, "HTML 首屏缺少判断卡")
        return
    label, shown = (unescape(part).strip() for part in card.groups())
    stage = next((key for key, words in STAGE_DECISIONS.items() if words[0] == label), None)
    if stage is None:
        add_error(errors, f"HTML 首屏判断卡标签不认识：{label}")
        return
    levels = issue_ids_by_level(current_issue_section(md))
    limited = sum(record.get("状态", "") in LIMITED_STATES for record in markdown_detail_records(md))
    expected = stage_decision(
        stage, verdict, {key: len(value) for key, value in levels.items()}, limited, len(markdown_accepted_records(md))
    )[1]
    if shown != expected:
        add_error(errors, f"HTML 首屏判断和总论矛盾：首屏写“{shown}”，按总论和问题清单应为“{expected}”")


def validate_html_issues(md: str, html: str, errors: list[str]) -> None:
    """问题卡里给用户看的每一项都要和 Markdown 一致。"""
    cards = {}
    for body in re.findall(r"(?s)<article\b[^>]*>(.*?)</article>", html):
        text = html_to_text(body)
        match = ISSUE_ID_RE.search(text)
        if match:
            cards.setdefault(match.group(0), text)
    for record in markdown_issue_records(md):
        issue_id = record.get("编号", "")
        if issue_id not in cards:
            continue  # 缺编号另有报错
        for field in ("位置", "依据", "问题", "风险", "建议", "关闭条件"):
            value = re.sub(r"\s+", " ", record.get(field, "")).strip()
            if value and value not in cards[issue_id]:
                add_error(errors, f"HTML 问题 {issue_id} 的“{field}”和 Markdown 不一致；用 render_html_report.py 重新生成")


def issue_ids(text: str) -> set[str]:
    return set(ISSUE_ID_RE.findall(text))


def check_ids(text: str) -> set[str]:
    return set(CHECK_ID_RE.findall(text))


def section_after_heading(text: str, heading: str) -> str:
    match = re.search(rf"(?m)^##\s*{re.escape(heading)}\b.*$", text)
    if not match:
        return ""
    next_heading = re.search(r"(?m)^##\s+", text[match.end() :])
    end = match.end() + next_heading.start() if next_heading else len(text)
    return text[match.start() : end]


def current_issue_section(md: str) -> str:
    return section_after_heading(md, "当前问题")


def issue_ids_by_level(text: str) -> dict[str, set[str]]:
    return {level: set(re.findall(rf"\b{level}-\d{{2,4}}\b", text)) for level in ISSUE_LEVELS}


def mentioned_issue_counts(text: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for amount, level in re.findall(r"存在\s*(\d+)\s*项\s*(P[012])\b", text):
        counts[level] = int(amount)
    return counts


def remove_current_issue_section(md: str) -> str:
    section = current_issue_section(md)
    return md.replace(section, "", 1) if section else md


def markdown_row_cells(row: str) -> list[str]:
    return [cell.strip() for cell in row.strip().strip("|").split("|")]


def markdown_detail_records(md: str) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    headers: list[str] = []
    for line in remove_current_issue_section(md).splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = markdown_row_cells(line)
        if "检查ID" in cells and "结果与证据" in cells:
            headers = cells
            continue
        if not headers or not CHECK_ID_RE.search(line) or len(cells) != len(headers):
            continue
        record = dict(zip(headers, cells))
        record["__row"] = line.strip()
        records.append(record)
    return records


def markdown_issue_records(md: str) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    headers: list[str] = []
    for line in current_issue_section(md).splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = markdown_row_cells(line)
        if cells and cells[0] == "编号":
            headers = cells
            continue
        if not headers or len(cells) != len(headers) or not ISSUE_ID_RE.fullmatch(cells[0]):
            continue
        records.append(dict(zip(headers, cells)))
    return records


def markdown_accepted_records(md: str) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    headers: list[str] = []
    for line in section_after_heading(md, "已接受风险").splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = markdown_row_cells(line)
        if cells and cells[0] == "编号":
            headers = cells
            continue
        if headers and len(cells) == len(headers) and ISSUE_ID_RE.fullmatch(cells[0]):
            records.append(dict(zip(headers, cells)))
    return records


def html_detail_records(html: str) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    for table in re.findall(r"(?is)<table\b[^>]*>.*?</table>", html):
        header_match = re.search(r"(?is)<thead\b[^>]*>.*?<tr\b[^>]*>(.*?)</tr>.*?</thead>", table)
        if not header_match:
            continue
        headers = [html_to_text(cell).strip() for cell in re.findall(r"(?is)<th\b[^>]*>(.*?)</th>", header_match.group(1))]
        if "检查ID" not in headers or "结果与证据" not in headers:
            continue
        body_match = re.search(r"(?is)<tbody\b[^>]*>(.*?)</tbody>", table)
        if not body_match:
            continue
        for row in re.findall(r"(?is)<tr\b[^>]*>(.*?)</tr>", body_match.group(1)):
            cells = [html_to_text(cell).strip() for cell in re.findall(r"(?is)<td\b[^>]*>(.*?)</td>", row)]
            if len(cells) != len(headers):
                continue
            record = dict(zip(headers, cells))
            record["__row"] = html_to_text(row)
            records.append(record)
    return records


def html_metric_count(html: str, level: str) -> int | None:
    label = {"P0": "P0 废标/阻断", "P1": "P1 重大风险", "P2": "P2 一般优化"}[level]
    match = re.search(
        rf'(?is)<div\s+class="metric\s+[^"]+"[^>]*>\s*<b>\s*(\d+)\s*</b>\s*<span>\s*{re.escape(label)}\s*</span>',
        html,
    )
    return int(match.group(1)) if match else None


def html_metric_class(html: str, label: str) -> str | None:
    match = re.search(
        rf'(?is)<div\s+class="metric\s+([^"]+)"[^>]*>\s*<b>\s*\d+\s*</b>\s*<span>\s*{re.escape(label)}\s*</span>',
        html,
    )
    return match.group(1).strip() if match else None


def html_tag_block(text: str, tag: str) -> str:
    match = re.search(rf"(?is)<{tag}\b[^>]*>.*?</{tag}>", text)
    return match.group(0) if match else ""


def validate_html_template_skeleton(html: str, errors: list[str]) -> None:
    template_path = Path(__file__).resolve().parents[1] / "references" / "html-report-template.html"
    if not template_path.exists():
        add_error(errors, "找不到 HTML 黄金模板，无法校验模板骨架")
        return
    template = template_path.read_text(encoding="utf-8")
    for tag in ("style", "script"):
        if html_tag_block(html, tag) != html_tag_block(template, tag):
            add_error(errors, f"HTML {tag} 与黄金模板不一致；正式报告必须由 render_html_report.py 生成")

    required_markers = [
        'id="top" class="hero"',
        'class="decision-strip"',
        'class="scorebar"',
        'class="toolbar"',
        'id="next-section"',
        'class="detail-body"',
        'class="table-status',
    ]
    for marker in required_markers:
        if marker not in html:
            add_error(errors, f"HTML 缺少黄金模板结构：{marker}")

    targets = set(re.findall(r'data-target="([^"]+)"', html))
    element_ids = set(re.findall(r'id="([^"]+)"', html))
    dangling = sorted(targets - element_ids)
    if dangling:
        add_error(errors, "HTML 导航存在无效目标：" + ", ".join(dangling))

    ordered_sections = [
        "p0-section",
        "p1-section",
        "p2-section",
        "accepted-section",
        "next-section",
        "g01-section",
        "g02-section",
        "g03-section",
        "g04-section",
        "g05-section",
        "g06-section",
        *[f"d{i:02d}-section" for i in range(12)],
        "tender-section",
        "pre-section",
    ]
    present = [(section_id, html.find(f'id="{section_id}"')) for section_id in ordered_sections if f'id="{section_id}"' in html]
    positions = [position for _, position in present]
    if positions != sorted(positions):
        add_error(errors, "HTML 章节顺序与黄金模板不一致；必须为问题区、下一步、G、D、PRE")

    header = re.compile(
        r"(?is)<thead>\s*<tr>\s*"
        r"<th[^>]*aria-label=\"状态\"[^>]*></th>\s*"
        r"<th>检查ID</th>\s*<th>检查项</th>\s*<th>检查范围</th>\s*<th>结果与证据</th>\s*"
        r"</tr>\s*</thead>"
    )
    detail_table_count = len(re.findall(r'(?is)<details id="(?:g\d{2}|d\d{2}|tender|pre)-section".*?</details>', html))
    if len(header.findall(html)) != detail_table_count:
        add_error(errors, "HTML 检查明细表未全部保留黄金模板固定表头")


def has_issue_heading(text: str, level: str) -> bool:
    return bool(re.search(rf"(?m)^#{{2,4}}\s*(?:当前问题[：:]\s*)?{level}\b", text))


def mentions_positive_issue_count(text: str, level: str) -> bool:
    return bool(re.search(rf"存在\s*[1-9]\d*\s*项\s*{level}\b", text))


def built_in_check_ids() -> list[str]:
    card_path = Path(__file__).resolve().parents[1] / "references" / "acceptance-card.md"
    if not card_path.exists():
        return []
    card = card_path.read_text(encoding="utf-8")
    return sorted(set(re.findall(r"\b(?:PRE|G\d{2}|D\d{2})-\d{2}\b", card)))


def add_error(errors: list[str], message: str) -> None:
    errors.append(f"ERROR: {message}")


def add_warn(warnings: list[str], message: str) -> None:
    warnings.append(f"WARN: {message}")


def is_full_stage(stage: str) -> bool:
    return stage in FULL_STAGES


def has_detail_rows(md: str) -> bool:
    return bool(CHECK_ID_RE.search(md))


def validate_detail_record(
    record: dict[str, str],
    surface: str,
    errors: list[str],
    warnings: list[str],
) -> None:
    scope = record.get("检查范围", record.get("检查动作", "")).strip()
    result = record.get("结果与证据", "").strip()
    row = record.get("__row", "")
    check_id = record.get("检查ID", "未知检查项")

    if len(scope) > MAX_SCOPE_LENGTH:
        add_warn(warnings, f"{surface} {check_id} 检查范围超过 {MAX_SCOPE_LENGTH} 字，应只保留核对对象和动作")
    if ISSUE_ID_RE.search(scope):
        add_error(errors, f"{surface} {check_id} 检查范围不得写问题编号，请移到结果与证据")
    if SCOPE_EVIDENCE_RE.search(scope):
        add_error(errors, f"{surface} {check_id} 检查范围不得写具体页码证据，请移到结果与证据")
    if SCOPE_FINDING_RE.search(scope) or "建议：" in scope:
        add_error(errors, f"{surface} {check_id} 检查范围混入了证据或建议")

    row_issue_ids = issue_ids(row)
    level = record.get("状态", "")
    if level in ISSUE_LEVELS and not any(issue_id.startswith(f"{level}-") for issue_id in row_issue_ids):
        # 否则明细里有 P0，首屏却按“当前问题”统计成没有问题。
        add_error(errors, f"{surface} {check_id} 状态是 {level}，必须关联同级问题编号（如 {level}-01），并写进“当前问题”")
    if row_issue_ids and "关联 P" not in result:
        add_error(errors, f"{surface} {check_id} 问题项必须在结果与证据中写“关联 Pxx-xx”")
    if row_issue_ids:
        parts = [part.strip() for part in re.split(r"[；;]", result) if part.strip()]
        issue_part_indexes = [index for index, part in enumerate(parts) if ISSUE_ID_RE.search(part)]
        if len(parts) < 3 or not issue_part_indexes or issue_part_indexes[0] < 2:
            add_error(errors, f"{surface} {check_id} 问题项结果与证据必须写“位置；明确结论；关联 Pxx-xx”")
        else:
            conclusion = parts[issue_part_indexes[0] - 1]
            conclusion_core = re.sub(r"[\s，。,:：、（）()]+", "", conclusion)
            if len(conclusion_core) < 4 or conclusion_core in {"同上", "异常", "不通过", "有问题"}:
                add_error(errors, f"{surface} {check_id} 问题项缺少针对该检查项的一句明确结论")
    for marker in ("建议：", "风险：", "问题：", "详见当前问题清单"):
        if marker in result:
            add_error(errors, f"{surface} {check_id} 结果与证据不得重复展开问题、风险或建议")


def validate_issue_record(record: dict[str, str], errors: list[str]) -> None:
    issue_id = record.get("编号", "未知问题")
    required = {"编号", "检查ID", "位置", "依据", "问题", "风险", "建议"}
    missing = sorted(required - set(record))
    if missing:
        add_error(errors, f"Markdown {issue_id} 问题表缺少字段：" + "、".join(missing))
        return
    basis = record.get("依据", "").strip()
    if not basis:
        add_error(errors, f"Markdown {issue_id} 缺少依据")
        return
    if "G04-05" in record.get("检查ID", "") and SOURCE_DOUBT_RE.search(record.get("问题", "")):
        add_error(errors, f"Markdown {issue_id} 把招标原文疑点误判为固定格式不保真；原文一致时应通过并单列疑点")
    if SKILL_BASIS_RE.search(basis):
        return
    if LIMITED_BASIS_RE.search(basis) and VISIBLE_SOURCE_RE.search(basis):
        return  # 物理页映射不出时写可见章节条款并标受限，契约允许
    if not PHYSICAL_SOURCE_RE.search(basis) or not VISIBLE_SOURCE_RE.search(basis):
        if INTERNAL_SOURCE_RE.search(basis):
            add_error(errors, f"Markdown {issue_id} 不能把 REQ-ID、block_id 或 body_index 作为唯一依据")
        else:
            add_error(errors, f"Markdown {issue_id} 的招标依据必须同时包含物理页和可见章节、条款或表名")


def validate_accepted_risks(md: str, ledger_ids: set[str], errors: list[str]) -> set[str]:
    records = markdown_accepted_records(md)
    accepted_ids = {record["编号"] for record in records}
    for record in records:
        issue_id = record["编号"]
        if issue_id.startswith("P0"):
            add_error(errors, f"已接受风险 {issue_id}：P0 不能接受关闭，必须整改或留在当前问题")
        missing = [field for field in ACCEPTED_FIELDS if not record.get(field, "").strip()]
        if missing:
            add_error(errors, f"已接受风险 {issue_id} 缺少字段：" + "、".join(missing))
    for issue_id in sorted(accepted_ids & ledger_ids):
        add_error(errors, f"{issue_id} 不能同时写在当前问题和已接受风险")
    for record in markdown_detail_records(md):
        state, row_ids = record.get("状态", ""), issue_ids(record.get("__row", ""))
        check_id = record.get("检查ID", "未知检查项")
        if state == "已接受" and not row_ids & accepted_ids:
            add_error(errors, f"{check_id} 状态为已接受，但未关联已接受风险中的编号")
        if state in ISSUE_LEVELS and row_ids and row_ids <= accepted_ids:
            add_error(errors, f"{check_id} 关联的问题已接受，状态应写已接受")
    return accepted_ids


def validate_markdown(md: str, stage: str) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    issue_section = current_issue_section(md)
    ledger_ids = issue_ids(issue_section)
    accepted_ids = validate_accepted_risks(md, ledger_ids, errors)
    all_ids = issue_ids(md)

    if UNRESOLVED_PLACEHOLDER_RE.search(strip_inline_code(md)):
        add_error(errors, "Markdown 存在未替换的 {{...}} 占位符；引用被检文件残留的占位符时请用反引号包住")

    for section, pattern in REQUIRED_SECTIONS.items():
        if not re.search(pattern, md):
            add_error(errors, f"Markdown 缺少精确章节：{section}")

    for label in ("核验方式", "本轮验收卡"):
        if re.search(rf"(?m)^\|\s*{re.escape(label)}\s*\|", md):
            add_error(errors, f"报告信息不再展示“{label}”；请从 Markdown 信息表删除")

    if all_ids and not ledger_ids | accepted_ids:
        add_error(errors, "Markdown 存在 P0/P1/P2 编号，但当前问题区没有唯一问题台账")
    for issue_id in sorted(all_ids - ledger_ids - accepted_ids):
        add_error(errors, f"Markdown 问题编号未进入当前问题清单：{issue_id}")

    if is_full_stage(stage):
        for group in REQUIRED_GROUPS:
            if group not in md:
                add_error(errors, f"Markdown 缺少验收卡检查组：{group}")

        for check_id in built_in_check_ids():
            if check_id not in md:
                add_error(errors, f"Markdown 缺少内置验收卡检查项：{check_id}")
    elif not any(group in md for group in REQUIRED_GROUPS):
        add_warn(warnings, "局部/章节检查未出现 PRE/G/D 检查组；请确认报告范围是否写清")

    if is_full_stage(stage) or has_detail_rows(md):
        for field in REQUIRED_DETAIL_FIELDS:
            if field not in md:
                add_error(errors, f"验收卡明细缺少字段：{field}")

    if is_full_stage(stage) and "验收卡覆盖率摘要" not in md:
        add_warn(warnings, "完整检查建议包含验收卡覆盖率摘要")

    if is_full_stage(stage):
        required_card_summary = [
            ("验收卡覆盖率摘要", r"验收卡覆盖率摘要"),
            ("项目增量项", r"项目增量项"),
            ("TENDER项", r"TENDER\s*项"),
            ("未映射要求", r"未映射要求"),
        ]
        for label, pattern in required_card_summary:
            if not re.search(pattern, md):
                add_error(errors, f"报告信息中的验收卡摘要缺少字段：{label}")

    if re.search(r"(?m)^##\s*本轮验收卡信息\b", md):
        add_error(errors, "不要输出独立的“本轮验收卡信息”章节；验收卡路径和覆盖率摘要应写入报告信息")

    for pattern, message in FORBIDDEN_PATTERNS:
        if pattern.search(md):
            add_error(errors, message)

    # Empty issue sections are discouraged. It is acceptable to mention "未发现明确 P0"
    # in summary, but not to render an empty P0 issue heading.
    if re.search(r"(?m)^#{2,4}\s*P0.*\n\s*(未发现|无)\b", md):
        add_warn(warnings, "Markdown 可能存在空 P0 问题标题；无 P0 时建议只在总论说明")

    if (re.search(r"\bP0-\d{2,4}\b", md) or mentions_positive_issue_count(md, "P0")) and not has_issue_heading(md, "P0"):
        add_error(errors, "Markdown 存在 P0 问题或 P0 数量，但未在当前问题区列出 P0 小节")

    if "首页摘要" in md and md.count("首页摘要") > 1:
        add_warn(warnings, "Markdown 出现多处“首页摘要”，可能有重复摘要")

    ledger_by_level = issue_ids_by_level(issue_section)
    for level, expected in mentioned_issue_counts(md).items():
        actual = len(ledger_by_level[level])
        if expected != actual:
            add_error(errors, f"Markdown {level} 数量应按当前问题清单统计：摘要写 {expected}，清单为 {actual}")

    validate_verdict(md, errors)
    for record in markdown_detail_records(md):
        validate_detail_record(record, "Markdown", errors, warnings)
    issue_records = markdown_issue_records(md)
    parsed_issue_ids = {record.get("编号", "") for record in issue_records}
    for issue_id in sorted(ledger_ids - parsed_issue_ids):
        add_error(errors, f"Markdown 当前问题 {issue_id} 未进入含“依据”字段的固定问题表")
    for record in issue_records:
        validate_issue_record(record, errors)

    return errors, warnings


def validate_html(md: str, html: str) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    html_text = html_to_text(html)
    ledger_by_level = issue_ids_by_level(current_issue_section(md))
    md_ids = issue_ids(md)
    html_ids = issue_ids(html_text)

    validate_html_template_skeleton(html, errors)
    fixed = {"报告信息", "总论与提交判断", "当前问题", "已接受风险", "下一步建议", "检查明细"}
    for title in re.findall(r"(?m)^##\s+(.+?)\s*$", md):  # HTML 可折叠，不能删小节（如签章页清单、承诺完整性）
        if title in fixed or re.match(r"^(?:G\d{2}|D\d{2}|TENDER|PRE)\b", title):
            continue
        if title not in html_text:
            add_error(errors, f"HTML 缺少 Markdown 小节：{title}；用 render_html_report.py 重新生成")

    if UNRESOLVED_PLACEHOLDER_RE.search(strip_inline_code(html)):
        add_error(errors, "HTML 存在未替换的 {{...}} 占位符")

    for group in REQUIRED_GROUPS:
        if group in md and group not in html_text:
            add_error(errors, f"HTML 缺少 Markdown 中的检查组：{group}")

    for check_id in sorted(check_ids(md)):
        if check_id not in html_text:
            add_error(errors, f"HTML 缺少 Markdown 中的检查项：{check_id}")

    for section, pattern in REQUIRED_SECTIONS.items():
        if not re.search(pattern, md):
            continue
        if section == "报告信息":
            present = 'class="meta" aria-label="报告信息"' in html
        elif section == "总论与提交判断":
            present = 'class="verdict"' in html and 'class="decision-strip"' in html
        elif section == "当前问题":
            present = section in html_text or not markdown_issue_records(md)
        else:
            present = section in html_text
        if not present:
            add_error(errors, f"HTML 缺少 Markdown 中的主要章节：{section}")

    missing = sorted(md_ids - html_ids)
    if missing:
        add_error(errors, "HTML 缺少问题编号：" + ", ".join(missing))
    extra = sorted(html_ids - md_ids)
    if extra:
        add_error(errors, "HTML 出现 Markdown 没有的问题编号：" + ", ".join(extra))

    metric_labels = {"P0": "P0 废标/阻断", "P1": "P1 重大风险", "P2": "P2 一般优化"}
    for level in ISSUE_LEVELS:
        metric = html_metric_count(html, level)
        if metric is not None and metric != len(ledger_by_level[level]):
            add_error(errors, f"HTML {level} 指标卡数量应按当前问题清单统计：指标为 {metric}，清单为 {len(ledger_by_level[level])}")
        metric_class = html_metric_class(html, metric_labels[level])
        expected_class = "clear" if len(ledger_by_level[level]) == 0 else level.lower()
        if metric_class != expected_class:
            add_error(errors, f"HTML {level} 指标卡颜色错误：数量为 {len(ledger_by_level[level])} 时必须使用 {expected_class} 状态")

    for pattern, message in FORBIDDEN_PATTERNS:
        if pattern.search(html_text):
            add_error(errors, f"HTML {message}")

    if html_text.count("首页摘要") > 1:
        add_warn(warnings, "HTML 出现多处“首页摘要”，可能重复")

    if 'id="p0-section"' in html and not re.search(r"\bP0-\d{2,4}\b", html_text):
        add_error(errors, "HTML 存在空 P0 区块；无 P0 时不要列空问题区")

    if re.search(r"\b本轮验收卡信息\b", html_text) or 'id="card-section"' in html or 'data-target="card-section"' in html:
        add_error(errors, "HTML 不要输出独立的“本轮验收卡信息”章节或验收卡导航；相关信息应放在报告信息中")

    for label in ("核验方式", "本轮验收卡"):
        if re.search(rf"(?is)<strong>\s*{re.escape(label)}\s*</strong>", html):
            add_error(errors, f"HTML 报告信息不应展示“{label}”")

    if "table-status pass" in html and "pass-row" not in html:
        add_error(errors, "HTML 通过行必须支持整行绿色文字样式：缺少 pass-row 样式或脚本标记")

    if "table-status" in html:
        for marker in ("compact-check-table", "check-summary"):
            if marker not in html:
                add_error(errors, f"HTML 缺少精简明细表支持：{marker}")

    if "查看证据" in html_text or "row-evidence" in html:
        add_error(errors, "HTML 不应生成“查看证据”折叠控件；证据应直接显示")

    for record in html_detail_records(html):
        validate_detail_record(record, "HTML", errors, warnings)

    validate_html_issues(md, html, errors)
    validate_html_decision(md, html, errors)
    source = re.search(r'<meta name="source-markdown-sha256" content="([^"]*)">', html)
    if not source or source.group(1) != markdown_digest(md):
        add_error(errors, "HTML 不是由当前 Markdown 生成的（指纹不符）；用 render_html_report.py 重新生成")

    return errors, warnings


def sha256_file(path: str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()



def atomic_write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def file_ref(path: str) -> dict[str, str]:
    resolved = Path(path).resolve()
    return {"path": str(resolved), "sha256": sha256_file(str(resolved))}


def report_payload(args: argparse.Namespace, md: str) -> tuple[dict[str, object], list[str]]:
    """Summarize recorded review evidence, never claim to re-run the review."""
    errors: list[str] = []
    info = {}
    for line in section_after_heading(md, "报告信息").splitlines():
        cells = markdown_row_cells(line)
        if len(cells) == 2:
            info[cells[0]] = cells[1]
    artifacts = {}
    if not args.document and not args.pdf:
        errors.append("report requires at least one --document or --pdf")
    for label, raw, suffixes, key in (
        ("document", args.document, {".md", ".docx"}, "文档SHA256"),
        ("pdf", args.pdf, {".pdf"}, "PDF SHA256"),
    ):
        if not raw:
            continue
        if not Path(raw).is_file() or Path(raw).suffix.lower() not in suffixes:
            errors.append(f"report requires an existing --{label} file with suffix {sorted(suffixes)}")
            continue
        artifacts[label] = file_ref(raw)
        if info.get(key, "").lower() != artifacts[label]["sha256"]:
            errors.append(f"报告信息 {key} must match the actual file SHA256")
    scope = info.get("检查范围", "").strip()
    if not scope:
        errors.append("报告信息 requires 检查范围")
    records = markdown_detail_records(md)
    if not records:
        errors.append("report requires actual check detail rows")
    seen = set()
    checks = []
    allowed = {"通过": "PASS", "不适用": "NOT_APPLICABLE", "P0": "FAIL", "P1": "FAIL", "P2": "FAIL",
               "已接受": "ACCEPTED", "受限": "NOT_EXECUTED", "受限未执行": "NOT_EXECUTED", "未执行": "NOT_EXECUTED"}
    for record in records:
        check_id = record.get("检查ID", "")
        if not CHECK_ID_RE.fullmatch(check_id) or check_id in seen:
            errors.append(f"invalid or duplicate check ID: {check_id}")
        seen.add(check_id)
        status = allowed.get(record.get("状态", ""))
        if not status:
            errors.append(f"{check_id}: unknown check status")
        scope_text = record.get("检查范围", record.get("检查动作", "")).strip()  # TENDER 表的列名是“检查动作”
        if not scope_text or not record.get("结果与证据", "").strip():
            errors.append(f"{check_id}: missing scope or evidence/reason")
        checks.append({"check_id": check_id, "status": status or "NOT_EXECUTED",
                       "scope": scope_text, "evidence": record.get("结果与证据", "")})
    if is_full_stage(args.stage):
        missing = set(built_in_check_ids()) - seen
        if missing:
            errors.append("missing actual detail rows: " + ", ".join(sorted(missing)))
        if not re.search(r"未映射要求(?:项)?\s*[:：]?\s*0(?!\d)", info.get("验收卡覆盖率摘要", "")):
            errors.append("full report must explicitly record 未映射要求0 in 验收卡覆盖率摘要")
    issues = markdown_issue_records(md)
    for record in issues:
        if not record.get("位置", "").strip() or not record.get("关闭条件", "").strip():
            errors.append(f"{record.get('编号')}: requires 位置 and 关闭条件")
    accepted = markdown_accepted_records(md)
    pending = [c for c in checks if c["status"] == "NOT_EXECUTED"]
    failures = [c for c in checks if c["status"] == "FAIL"]
    severe_rows = [r for r in records if r.get("状态") in {"P0", "P1"}]
    severe_issues = [r for r in issues if not r.get("编号", "").startswith("P2")]
    has_docx = "document" in artifacts and Path(args.document).suffix.lower() == ".docx"
    # 盖章版的检查对象就是盖章 PDF；其他整本阶段要 Word 成品和 PDF 都核过。
    sealed = args.stage in SEALED_STAGES
    complete_pair = "pdf" in artifacts and (has_docx or sealed)
    unreviewed_artifacts = []
    if not has_docx and not sealed:
        unreviewed_artifacts.append({"object": "DOCX", "status": "NOT_EXECUTED", "reason": "未提供 Word 成品，未执行 Word 保存后内容及结构核验"})
    if "pdf" not in artifacts:
        unreviewed_artifacts.append({"object": "PDF", "status": "NOT_EXECUTED", "reason": "未提供 PDF，未执行 PDF 全页视觉核验"})
    if errors:
        status = "INVALID"
    elif severe_issues or severe_rows:
        status = "BLOCKED"
    elif pending or not any(c["status"] in {"PASS", "ACCEPTED", "FAIL"} for c in checks):
        status = "INCOMPLETE"
    elif issues or failures:
        status = "OPEN_MINOR"  # 只剩 P2：不阻断，但不是通过
    elif not is_full_stage(args.stage) or not complete_pair:
        status = "SCOPED_PASS"
    elif accepted:
        status = "PASS_WITH_ACCEPTED_RISK"
    else:
        status = "PASS"
    payload = {"schema_version": "1.0", "producer": "bid-document-checker", "validator_version": VALIDATOR_VERSION,
               "validation_kind": "report_structure_and_binding",
               "review_source": "recorded_report_not_rerun", "status": status, "stage": args.stage,
               "scope": {"kind": "whole_document" if is_full_stage(args.stage) else "partial", "description": scope},
               "artifacts": artifacts, "report": file_ref(args.md), "checks": checks,
               "executed_checks": [c["check_id"] for c in checks if c["status"] != "NOT_EXECUTED"],
               "not_executed_checks": pending, "not_executed_artifacts": unreviewed_artifacts, "unclosed_issues": issues,
               "accepted_risks": accepted, "whole_document_pass": status == "PASS"}
    return payload, errors


def needs_html(stage: str) -> bool:
    """整本检查和差异复验是给用户看的正式报告，必须带 HTML；章节过程检查不强制。"""
    return is_full_stage(stage) or stage == "spot"


def run_validation(args: argparse.Namespace) -> int:
    # 退出码 0 只代表报告结构和文件绑定有效；文件是否通过看 review_status。
    try:
        md = read_text(args.md)
        errors, warnings = validate_markdown(md, args.stage)
        html_path = args.html
        if not html_path and getattr(args, "strict", False) and needs_html(args.stage):
            sibling = Path(args.md).with_suffix(".html")
            if sibling.exists():
                html_path = str(sibling)
            else:
                errors.append(f"正式报告缺 HTML 用户版：整本检查和差异复验必须运行 render_html_report.py --md {args.md} --html {sibling} --stage <阶段>，"
                              "再用 --html 校验；用户读 HTML，Markdown 只是内容源")
        try:
            ensure_safe_outputs([args.json_out], [args.md, html_path, args.document, args.pdf])
        except ValueError as exc:
            print(f"ERROR: {exc}")
            return 2
        if html_path:
            html_errors, html_warnings = validate_html(md, read_text(html_path))
            errors.extend(html_errors)
            warnings.extend(html_warnings)
        payload, binding_errors = ({}, []) if args.structure_only else report_payload(args, md)
        errors.extend(binding_errors)
    except (OSError, UnicodeError) as exc:
        print(f"ERROR: cannot read review input: {exc}")
        return 2
    for message in warnings + errors:
        print(message)
    if errors or (args.strict and warnings):
        return 1
    if args.structure_only:
        print("OK: report structure validated")
        return 0
    if args.json_out:
        atomic_write_json(Path(args.json_out), payload)
    print(f"OK: report structure and file binding validated; recorded review_status={payload['status']}; document review is recorded in the report")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--md", required=True, help="Markdown report path")
    parser.add_argument("--html", help="HTML report path")
    parser.add_argument(
        "--stage",
        default="full",
        choices=["full", "chapter", "draft", "final", "sealed", "spot", "chapter_review", "draft_review", "final_content_review", "sealed_final_review"],
        help="Report stage. Full/draft/final/sealed require all built-in checks; chapter/spot allow scoped reports.",
    )
    parser.add_argument("--strict", action="store_true", help="Treat warnings as errors")
    parser.add_argument("--json-out", help="Write validation result JSON")
    parser.add_argument("--structure-only", action="store_true", help="Check report structure only, without file binding")
    parser.add_argument("--document", help="Current DOCX")
    parser.add_argument("--pdf", help="Current PDF")
    return run_validation(parser.parse_args())


if __name__ == "__main__":
    # Windows 管道默认不是 UTF-8，中文和 ★ 会乱码或报错。
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
