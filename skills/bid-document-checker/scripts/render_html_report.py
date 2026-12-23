#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Render a bid-document-checker Markdown report through the golden HTML template."""

from __future__ import annotations

import argparse
import hashlib
import html
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import validate_report  # noqa: E402  总论结论的解析和一致性规则只维护一份


SKILL_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TEMPLATE = SKILL_ROOT / "references" / "html-report-template.html"
VALIDATOR = SKILL_ROOT / "scripts" / "validate_report.py"
GROUPS = ["G01", "G02", "G03", "G04", "G05", "G06"] + [f"D{i:02d}" for i in range(12)] + ["TENDER", "PRE"]
STATUS_CLASS = {
    "通过": "pass",
    "P0": "p0",
    "P1": "p1",
    "P2": "p2",
    "已接受": "note",
    "不适用": "note",
    "受限": "note",
    "受限未执行": "note",
    "未执行": "note",
}


# 首屏判断卡按阶段说话：标签、可进入、需修改、不建议。与 html-report-stage-profiles.md 一致。
STAGE_DECISIONS = {
    "chapter_review": ("合并判断", "可进入合并", "需修改后合并", "不建议合并"),
    "draft_review": ("定稿判断", "可进入定稿", "需补齐后再定稿", "不建议进入定稿"),
    "final_content_review": ("签章判断", "可进入签章", "需修正后签章", "不建议签章"),
    "sealed_final_review": ("提交判断", "建议提交", "需整改后提交", "不建议提交"),
    "spot": ("复核判断", "本范围可关闭", "需修改后复验", "本范围不通过"),
}
STAGE_ALIASES = {
    "chapter": "chapter_review",
    "draft": "draft_review",
    "final": "final_content_review",
    "sealed": "sealed_final_review",
}
VERDICT_LABELS = {"negative": "不通过", "conditional": "有条件通过", "pass": "通过"}


def esc(value: str) -> str:
    return html.escape(str(value), quote=True)


def md_cells(line: str) -> list[str]:
    return [part.strip() for part in line.strip().strip("|").split("|")]


def markdown_section(text: str, heading: str) -> str:
    match = re.search(rf"(?m)^##\s+{re.escape(heading)}\b.*$", text)
    if not match:
        raise ValueError(f"Markdown 缺少章节：{heading}")
    following = re.search(r"(?m)^##\s+", text[match.end() :])
    end = match.end() + following.start() if following else len(text)
    return text[match.start() : end]


def parse_key_value_table(block: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in block.splitlines():
        if not line.startswith("|"):
            continue
        row = md_cells(line)
        if len(row) != 2 or row[0] in {"字段", "---"} or row[0].startswith("---"):
            continue
        values[row[0]] = row[1]
    return values


def parse_issue_rows(md: str) -> dict[str, list[dict[str, str]]]:
    block = markdown_section(md, "当前问题")
    parsed: dict[str, list[dict[str, str]]] = {"P0": [], "P1": [], "P2": []}
    current = ""
    headers: list[str] = []
    required = {"编号", "检查ID", "位置", "依据", "问题", "风险", "建议"}
    for line in block.splitlines():
        level = re.match(r"^###\s+(P[012])\b", line)
        if level:
            current = level.group(1)
            headers = []
            continue
        if not current or not line.startswith("|"):
            continue
        row = md_cells(line)
        if row and row[0] == "编号":
            headers = row
            missing = required - set(headers)
            if missing:
                raise ValueError(f"{current} 问题表缺少字段：{', '.join(sorted(missing))}")
            continue
        if not headers or row[0].startswith("---"):
            continue
        if re.fullmatch(r"P[012]-\d+", row[0]):
            if len(row) != len(headers):
                raise ValueError(f"问题行字段数错误：{row[0]}")
            parsed[current].append(dict(zip(headers, row)))
    return parsed


def parse_accepted_rows(md: str) -> list[dict[str, str]]:
    if not re.search(r"(?m)^##\s+已接受风险\b", md):
        return []
    headers: list[str] = []
    rows: list[dict[str, str]] = []
    for line in markdown_section(md, "已接受风险").splitlines():
        if not line.startswith("|"):
            continue
        row = md_cells(line)
        if row[0] == "编号":
            headers = row
        elif headers and re.fullmatch(r"P[012]-\d+", row[0]) and len(row) == len(headers):
            rows.append(dict(zip(headers, row)))
    return rows


def parse_detail_rows(md: str) -> dict[str, list[dict[str, str]]]:
    parsed: dict[str, list[dict[str, str]]] = {}
    required = {"状态", "检查ID", "检查项", "检查范围", "结果与证据"}
    for group in GROUPS:
        match = re.search(rf"(?m)^##\s+{group}\b.*$", md)
        if not match:
            continue
        following = re.search(r"(?m)^##\s+", md[match.end() :])
        end = match.end() + following.start() if following else len(md)
        block = md[match.start() : end]
        headers: list[str] = []
        rows: list[dict[str, str]] = []
        for line in block.splitlines():
            if not line.startswith("|"):
                continue
            row = md_cells(line)
            if "检查ID" in row and "结果与证据" in row:
                headers = row
                if group == "TENDER" and "检查范围" not in headers:
                    # TENDER 表多一列招标依据，检查动作即检查范围；HTML 并入检查项一起显示。
                    headers = ["检查范围" if cell == "检查动作" else cell for cell in headers]
                missing = required - set(headers)
                if missing:
                    raise ValueError(f"{group} 明细表缺少字段：{', '.join(sorted(missing))}")
                continue
            if not headers or row[0].startswith("---"):
                continue
            if len(row) == len(headers) and re.fullmatch(rf"{group}-\d+", row[headers.index("检查ID")]):
                record = dict(zip(headers, row))
                if record.get("招标或项目依据"):
                    record["检查项"] = f"{record['检查项']}（依据：{record['招标或项目依据']}）"
                if record["状态"] not in STATUS_CLASS:
                    raise ValueError(f"{record['检查ID']} 使用未知状态：{record['状态']}")
                rows.append(record)
        if not rows:
            raise ValueError(f"{group} 没有检查明细")
        parsed[group] = rows
    return parsed


def parse_next_steps(md: str) -> list[str]:
    block = markdown_section(md, "下一步建议")
    steps = [re.sub(r"^\s*\d+\.\s*", "", line).strip() for line in block.splitlines() if re.match(r"^\s*\d+\.\s+", line)]
    if not steps:
        raise ValueError("下一步建议没有编号步骤")
    return [re.sub(r"\*\*(.*?)\*\*", r"\1", step) for step in steps]


def parse_conclusion(md: str) -> tuple[str, str]:
    markdown_section(md, "总论与提交判断")
    lead = validate_report.conclusion_lead(md)
    if not lead:
        raise ValueError("总论与提交判断为空")
    errors: list[str] = []
    validate_report.validate_verdict(md, errors)
    if errors:
        raise ValueError("；".join(error.removeprefix("ERROR: ") for error in errors))
    return VERDICT_LABELS[validate_report.parse_verdict(lead) or "conditional"], lead


def resolve_stage(stage: str | None, label: str) -> str:
    """--stage 优先；full 或未给时按报告信息里的检查阶段推断。"""
    if stage and stage != "full":
        return STAGE_ALIASES.get(stage, stage)
    inferred = infer_stage(label)
    return "sealed_final_review" if stage == "full" and inferred == "spot" else inferred


def stage_decision(stage: str, counts: dict[str, int], limited: int, accepted: int) -> tuple[str, str, str]:
    """返回（判断标签，判断结论，说明）。P0 → 不建议；P1 或受限 → 需修改；其余 → 可进入。"""
    label, positive, conditional, negative = STAGE_DECISIONS[stage]
    if counts["P0"]:
        return label, negative, "P0未清零，先完成阻断整改"
    if counts["P1"]:
        return label, conditional, "关闭P1并完成窄复查"
    if limited:
        return label, conditional, f"{limited}项受限未执行，补齐核验后再判断"
    if accepted:
        return label, f"{positive}，风险已接受", f"{accepted}项风险由用户接受，仍需落实"
    if counts["P2"]:
        return label, positive, f"{counts['P2']}项P2建议处理"
    return label, positive, "按当前检查范围未发现阻断"


def issue_title(problem: str) -> str:
    title = re.split(r"[，。；：]", problem, maxsplit=1)[0].strip()
    return title if len(title) <= 32 else title[:31] + "…"


def render_issue_section(level: str, rows: list[dict[str, str]]) -> str:
    labels = {
        "P0": ("当前问题：P0 废标/阻断项", "red", "项需整改"),
        "P1": ("当前问题：P1 重大风险", "orange", "项需整改"),
        "P2": ("当前问题：P2 一般优化", "yellow", "项优化"),
    }
    title, tag, suffix = labels[level]
    cards: list[str] = []
    for row in rows:
        css = "issue-card p0" if level == "P0" else ("fix-card" if level == "P1" else "issue-card p2")
        cards.append(
            f'''          <article class="{css}">
            <h3>{esc(row["编号"])} {esc(issue_title(row["问题"]))}</h3>
            <p><span class="field-label loc">位置</span>{esc(row["位置"])}；检查ID：{esc(row["检查ID"])}</p>
            <p><span class="field-label loc">依据</span>{esc(row["依据"])}</p>
            <p><span class="field-label problem">问题</span>{esc(row["问题"])} 风险：{esc(row["风险"])}</p>
            <p class="copy-text"><span class="field-label suggest">建议</span>{esc(row["建议"])}</p>
          </article>'''
        )
    wrapper_start = '        <div class="fix-list">\n' if level in {"P0", "P1"} else ""
    wrapper_end = "\n        </div>" if level in {"P0", "P1"} else ""
    return f'''    <details id="{level.lower()}-section" open>
      <summary><span class="summary-title">{title}</span><span class="summary-status"><span class="tag {tag}">{len(rows)} {suffix}</span></span></summary>
      <div class="detail-body">
{wrapper_start}{chr(10).join(cards)}{wrapper_end}
      </div>
    </details>
'''


def render_accepted_section(rows: list[dict[str, str]]) -> str:
    cards = [
        f'''        <article class="issue-card p2">
          <h3>{esc(row["编号"])} {esc(issue_title(row["风险"]))}</h3>
          <p><span class="field-label loc">位置</span>{esc(row["位置"])}；检查ID：{esc(row["检查ID"])}</p>
          <p><span class="field-label problem">风险</span>{esc(row["风险"])}</p>
          <p><span class="field-label loc">接受</span>{esc(row["接受人与日期"])}；{esc(row["接受理由"])}</p>
          <p><span class="field-label suggest">落实</span>{esc(row["仍需落实"])}</p>
        </article>'''
        for row in rows
    ]
    return f'''    <details id="accepted-section" open>
      <summary><span class="summary-title">已接受风险</span><span class="summary-status"><span class="tag yellow">{len(rows)} 项已接受</span></span></summary>
      <div class="detail-body">
{chr(10).join(cards)}
      </div>
    </details>

'''


FIXED_SECTIONS = {"报告信息", "总论与提交判断", "当前问题", "已接受风险", "下一步建议", "检查明细"}


def extra_sections(md: str) -> list[tuple[str, str]]:
    """模板之外的 ## 小节（如签章页清单、承诺完整性）：标题和正文，原样保留，不能在 HTML 里丢掉。"""
    found = []
    for match in re.finditer(r"(?m)^##\s+(.+?)\s*$", md):
        title = match.group(1).strip()
        code = title.split()[0]
        if title in FIXED_SECTIONS or code in GROUPS or code.startswith(("TENDER", "PRE")):
            continue
        following = re.search(r"(?m)^##\s+", md[match.end():])
        body = md[match.end(): match.end() + following.start() if following else len(md)]
        found.append((title, body.strip()))
    return found


def render_markdown_block(body: str) -> str:
    """把小节正文转成 HTML：表格保留全部行列，其余行按段落或列表输出。"""
    parts, lines, i = [], body.splitlines(), 0
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith("|") and i + 1 < len(lines) and re.match(r"^\|?\s*:?-{3,}", lines[i + 1].strip()):
            head = md_cells(line)
            i += 2
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(md_cells(lines[i])); i += 1
            thead = "".join(f"<th>{esc(cell)}</th>" for cell in head)
            tbody = "\n".join("<tr>" + "".join(f"<td>{esc(cell)}</td>" for cell in row) + "</tr>" for row in rows)
            parts.append(f"        <table>\n          <thead><tr>{thead}</tr></thead>\n          <tbody>\n{tbody}\n          </tbody>\n        </table>")
            continue
        if re.match(r"^(?:[-*]|\d+\.)\s+", line):
            parts.append(f"        <p>{esc(line)}</p>")
        elif line:
            parts.append(f"        <p>{esc(line.lstrip('#').strip())}</p>")
        i += 1
    return "\n".join(parts)


def render_extra_sections(sections: list[tuple[str, str]]) -> str:
    blocks = []
    for n, (title, body) in enumerate(sections, 1):
        blocks.append(f'''    <details id="extra{n}-section" open>
      <summary><span class="summary-title">{esc(title)}</span></summary>
      <div class="detail-body">
{render_markdown_block(body)}
      </div>
    </details>
''')
    return "\n".join(blocks)


def status_summary(rows: list[dict[str, str]]) -> tuple[str, str]:
    counts = {level: sum(row["状态"] == level for row in rows) for level in ["P0", "P1", "P2"]}
    parts = [f"{counts[level]}项{level}" for level in ["P0", "P1", "P2"] if counts[level]]
    accepted = sum(row["状态"] == "已接受" for row in rows)
    if accepted:
        parts.append(f"{accepted}项已接受")
    if not parts:
        return "green", "通过"
    css = "red" if counts["P0"] else ("orange" if counts["P1"] else "yellow")
    return css, " / ".join(parts)


def render_detail_rows(rows: list[dict[str, str]]) -> str:
    rendered: list[str] = []
    for row in rows:
        css = STATUS_CLASS[row["状态"]]
        rendered.append(
            f'<tr><td><span class="table-status {css}" aria-label="{esc(row["状态"])}"></span></td>'
            f'<td>{esc(row["检查ID"])}</td><td>{esc(row["检查项"])}</td>'
            f'<td>{esc(row["检查范围"])}</td><td>{esc(row["结果与证据"])}</td></tr>'
        )
    return "\n".join(rendered)


def replace_group(output: str, group: str, rows: list[dict[str, str]]) -> str:
    section_id = f"{group.lower()}-section"
    match = re.search(rf'(?s)<details id="{section_id}".*?</details>', output)
    if not match:
        raise ValueError(f"黄金模板缺少检查组：{group}")
    block = match.group(0)
    css, label = status_summary(rows)
    block, count = re.subn(
        r'<span class="tag">\{\{本组状态摘要\}\}</span>',
        f'<span class="tag {css}">{label}</span>',
        block,
        count=1,
    )
    if count != 1:
        raise ValueError(f"{group} 状态摘要占位符异常")
    block = re.sub(r"(?s)<tbody>.*?</tbody>", f"<tbody>\n{render_detail_rows(rows)}\n          </tbody>", block, count=1)
    return output[: match.start()] + block + output[match.end() :]


def remove_section_and_nav(output: str, section_id: str) -> str:
    output = re.sub(rf'(?s)\s*<details id="{section_id}".*?</details>\s*', "\n", output, count=1)
    output = re.sub(rf'\s*<button type="button" class="jump(?: active)?" data-target="{section_id}">.*?</button>', "", output, count=1)
    return output


def extract_tag(text: str, tag: str) -> str:
    match = re.search(rf"(?s)<{tag}[^>]*>.*?</{tag}>", text)
    return match.group(0) if match else ""


def infer_stage(label: str) -> str:
    if "盖章" in label:
        return "sealed_final_review"
    if "定稿" in label:
        return "final_content_review"
    if "初稿" in label:
        return "draft_review"
    if "章节" in label:
        return "chapter_review"
    return "spot"


def verify_output(template: str, output: str, details: dict[str, list[dict[str, str]]], issues: dict[str, list[dict[str, str]]], accepted: list[dict[str, str]]) -> None:
    if re.search(r"\{\{.*?\}\}", validate_report.strip_inline_code(output), flags=re.S):
        raise ValueError("HTML仍有未替换占位符")
    for tag in ["style", "script"]:
        if extract_tag(template, tag) != extract_tag(output, tag):
            raise ValueError(f"HTML的{tag}骨架与黄金模板不一致")
    expected_checks = {row["检查ID"] for rows in details.values() for row in rows}
    actual_checks = set(re.findall(r"<(?:td|span)[^>]*>((?:PRE|G\d{2}|D\d{2}|TENDER)-\d+)</(?:td|span)>", output))
    if expected_checks != actual_checks:
        raise ValueError("HTML检查ID与Markdown不一致")
    expected_issues = {row["编号"] for rows in [*issues.values(), accepted] for row in rows}
    problem_area = output.split('<section id="next-section"', 1)[0]
    actual_issues = set(re.findall(r"\bP[012]-\d+\b", problem_area))
    if expected_issues != actual_issues:
        raise ValueError("HTML当前问题与Markdown不一致")
    targets = set(re.findall(r'data-target="([^"]+)"', output))
    ids = set(re.findall(r'id="([^"]+)"', output))
    if not targets <= ids:
        raise ValueError("HTML导航存在无效目标：" + ", ".join(sorted(targets - ids)))


def render(args: argparse.Namespace) -> Path:
    md_path = Path(args.md).resolve()
    output_path = Path(args.html).resolve()
    template_path = Path(args.template).resolve()
    md = md_path.read_text(encoding="utf-8")
    template = template_path.read_text(encoding="utf-8")
    info = parse_key_value_table(markdown_section(md, "报告信息"))
    issues = parse_issue_rows(md)
    accepted = parse_accepted_rows(md)
    details = parse_detail_rows(md)
    steps = parse_next_steps(md)
    verdict, lead = parse_conclusion(md)

    project_name = args.project_name or info.get("项目") or info.get("项目名称")
    project_id = args.project_id or info.get("项目编号")
    if not project_name or not project_id:
        raise ValueError("HTML首屏必须有项目名称和项目编号；请写入报告信息或通过参数提供")

    counts = {level: len(issues[level]) for level in ["P0", "P1", "P2"]}
    limited_count = sum(row["状态"] in {"受限", "受限未执行", "未执行"} for rows in details.values() for row in rows)
    done_count = sum(len(rows) for rows in details.values()) - limited_count
    stage = resolve_stage(args.stage, info.get("检查阶段", ""))
    decision_label, submission, submission_note = stage_decision(stage, counts, limited_count, len(accepted))
    if counts["P0"]:
        p0_summary, p0_note = f"{counts['P0']}项P0未清零", "存在废标或提交阻断风险"
    elif counts["P1"]:
        p0_summary, p0_note = "P0已清零", "仍有重大风险需要整改"
    else:
        p0_summary, p0_note = "P0已清零", "未发现废标或提交阻断项"

    output = re.sub(r"(?s)\s*<!--\s*使用说明：.*?-->\s*", "\n", template, count=1)
    replacements = {
        "{{报告标题}}": f"{project_name}投标文件检查报告",
        "{{项目名称}}": project_name,
        "{{项目编号}}": project_id,
        "{{检查阶段}}": info.get("检查阶段", "未提供"),
        "{{通过/有条件通过/不通过}}": verdict,
        "{{总论摘要：写明 P0/P1/P2 数量、是否建议提交、最关键整改方向}}": lead,
        "{{阶段判断标签}}": decision_label,
        "{{阶段判断结论}}": submission,
        "{{提交判断说明}}": submission_note,
        "{{P0 状态摘要}}": p0_summary,
        "{{阻断风险说明}}": p0_note,
        "{{下一步动作摘要}}": "按问题等级整改",
        "{{复查范围或交付动作}}": steps[0],
        "{{P0 标签：如有 P0 必须整改；无 P0 可删除}}": f"{counts['P0']}项P0",
        "{{P1 标签}}": f"{counts['P1']}项P1",
        "{{P2 标签}}": f"{counts['P2']}项P2",
        "{{通过/无阻断标签}}": f"已完成{done_count}项检查",
        "{{报告版本}}": info.get("报告版本", "未提供"),
        "{{章节版本/初稿版本/定稿版本/盖章版本}}": info.get("检查阶段", "未提供"),
        "{{first_check/recheck/spot_check/final_gate}}": info.get("检查轮次", "未提供"),
        "{{招标人名称}}": info.get("招标人", "未提供"),
        "{{投标人名称}}": info.get("投标人", "未提供"),
        "{{招标文件名}}": info.get("招标文件", "未提供"),
        "{{检查对象文件名}}": info.get("检查对象", md_path.name),
        "{{PDF 页数或不适用}}": info.get("PDF页数", "不适用"),
        "{{检查时间}}": info.get("检查时间", "未提供"),
        "{{总检查项/项目增量项/TENDER项/已完成项/受限未执行项/未回填项/未映射要求项/是否闭环}}": info.get("验收卡覆盖率摘要", f"已完成项{done_count}；受限未执行项{limited_count}"),
        "{{P0数量}}": str(counts["P0"]),
        "{{P1数量}}": str(counts["P1"]),
        "{{P2数量}}": str(counts["P2"]),
        "{{已完成检查项数}}": str(done_count),
        "{{受限未执行项数}}": str(limited_count),
    }
    for source, target in replacements.items():
        output = output.replace(source, esc(target))

    for level in ["P0", "P1", "P2"]:
        if counts[level] == 0:
            output = output.replace(f'<div class="metric {level.lower()}">', '<div class="metric clear">', 1)

    if not (counts["P0"] or counts["P1"] or limited_count):
        output = output.replace('<div class="decision-card warning">', '<div class="decision-card good">', 1)
    if counts["P0"]:
        output = output.replace('<div class="decision-card good">\n              <span>阻断风险</span>', '<div class="decision-card warning">\n              <span>阻断风险</span>', 1)
    else:
        output = re.sub(r'\s*<span class="tag red">0项P0</span>', "", output, count=1)

    for level in ["P0", "P1", "P2"]:
        section_id = f"{level.lower()}-section"
        if issues[level]:
            output, count = re.subn(
                rf'(?s)\s*<details id="{section_id}".*?</details>\s*',
                "\n" + render_issue_section(level, issues[level]) + "\n",
                output,
                count=1,
            )
            if count != 1:
                raise ValueError(f"黄金模板缺少问题区：{level}")
        else:
            output = remove_section_and_nav(output, section_id)
            output = re.sub(rf'\s*<span class="tag (?:red|orange|yellow)">0项{level}</span>', "", output, count=1)

    if accepted:
        next_button = '<button type="button" class="jump" data-target="next-section">'
        output = output.replace(next_button, f'<button type="button" class="jump" data-target="accepted-section">已接受风险</button>\n        {next_button}', 1)
        accepted_html = render_accepted_section(accepted) + '    <section id="next-section"'
        output = re.sub(r'[ \t]*<section id="next-section"', lambda _: accepted_html, output, count=1)

    next_match = re.search(r'(?s)(<section id="next-section".*?<ol>).*?(</ol>)', output)
    if not next_match:
        raise ValueError("黄金模板缺少下一步列表")
    step_html = "\n".join(f"          <li>{esc(step)}</li>" for step in steps)
    output = output[: next_match.start()] + next_match.group(1) + "\n" + step_html + "\n        " + next_match.group(2) + output[next_match.end() :]

    extras = extra_sections(md)
    if extras:
        end = re.search(r'(?s)<section id="next-section".*?</section>\n', output)
        output = output[: end.end()] + "\n" + render_extra_sections(extras) + output[end.end():]
        next_button = '<button type="button" class="jump" data-target="next-section">下一步</button>'
        buttons = "".join(f'\n        <button type="button" class="jump" data-target="extra{n}-section">{esc(title)}</button>' for n, (title, _) in enumerate(extras, 1))
        output = output.replace(next_button, next_button + buttons, 1)

    for group in GROUPS:
        if group in details:
            output = replace_group(output, group, details[group])
        else:
            output = remove_section_and_nav(output, f"{group.lower()}-section")

    verify_output(template, output, details, issues, accepted)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(output, encoding="utf-8")

    if not args.no_validate:
        validator_stage = args.stage or stage  # 显式 --stage 按原样校验，full 仍要求全部检查项
        command = [sys.executable, str(VALIDATOR), "--structure-only", "--md", str(md_path), "--html", str(output_path), "--stage", validator_stage, "--strict"]
        subprocess.run(command, check=True)
    return output_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--md", required=True, help="Markdown report path")
    parser.add_argument("--html", required=True, help="Output HTML path")
    parser.add_argument("--template", default=str(DEFAULT_TEMPLATE), help="Golden HTML template path")
    parser.add_argument("--project-name", help="Fallback project name when Markdown report info omits it")
    parser.add_argument("--project-id", help="Fallback project number when Markdown report info omits it")
    parser.add_argument("--stage", choices=["full", "chapter", "draft", "final", "sealed", "spot", "chapter_review", "draft_review", "final_content_review", "sealed_final_review"])
    parser.add_argument("--no-validate", action="store_true", help="Skip validate_report.py; intended only for renderer unit tests")
    args = parser.parse_args()
    try:
        output = render(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    print(f"OK: rendered {output}")
    print(f"SHA256: {digest}")
    return 0


if __name__ == "__main__":
    # Windows 管道默认不是 UTF-8，中文和 ★ 会乱码或报错。
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
