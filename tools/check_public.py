#!/usr/bin/env python3
"""公开前检查：拦住本机路径、真实单位和个人信息、密钥，以及仓库外的依赖。

检查 Git 已跟踪和待加入的文件，包括 DOCX、XLSX 里的文字和文件属性。
仓库根目录有 .private-terms（不提交，每行一个词）时，一并查这些词，报错不显示词本身。
退出码：0 通过；1 有问题。
"""

from __future__ import annotations

import io
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SELF = Path(__file__).resolve()
TERMS_FILE = ROOT / ".private-terms"
MARKETPLACE = ROOT / ".claude-plugin" / "marketplace.json"

RULES = [
    ("本机路径", re.compile(r"/Users/(?!zhangsan/)[\w.-]+/|/Volumes/\w|/home/(?!runner/)[\w.-]+/|[A-Za-z]:\\+Users\\+\w|~/[\w.\u4e00-\u9fff]"),
     "改成相对路径，或写成 <目录> 这样的占位"),
    ("真实单位", re.compile(r"(?<![\u4e00-\u9fff])(?![\u4e00-\u9fff]{0,12}(?:示例|竞争公司))[\u4e00-\u9fff]{3,24}(?:有限公司|有限责任公司|股份公司)"),
     "换成“示例投标人有限公司”这类虚构名称"),
    ("真实项目编号", re.compile(r"(?<![A-Za-z0-9-])(?!DEMO|REQ|SCORE|REV|ISO|IEC|SHA|UTF|RFC|CWE)[A-Z]{3,6}-?\d{5,}(?!\d)"),
     "换成 DEMO-2026-001 这类虚构编号"),
    ("手机号", re.compile(r"(?<![\w.])1[3-9]\d{9}(?![\w.])"), "删除"),
    ("身份证号", re.compile(r"(?<![0-9A-Za-z])\d{17}[\dXx](?![0-9A-Za-z])"), "删除"),
    ("统一社会信用代码", re.compile(r"(?<![0-9A-Za-z])9[1-3]\d{6}[0-9A-HJ-NPQRTUWXY]{10}(?![0-9A-Za-z])"), "删除"),
    ("邮箱", re.compile(r"[\w.+-]+@(?!example\.)[\w-]+\.[A-Za-z]{2,}"), "删除，或换成 name@example.com"),
    ("密钥", re.compile(r"sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY"),
     "立刻作废这个密钥，再删除"),
]
OUTSIDE_SKILL_RE = re.compile(r"`(?:\.\./)+[^`]+`")
RESOURCE_RE = re.compile(r"(?<![\w/.-])((?:scripts|references|examples|tests)/[\w./-]+\.\w+)")


def repo_files() -> list[Path]:
    output = subprocess.run(
        ["git", "-c", "core.quotepath=false", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT, capture_output=True, check=True,
    ).stdout.decode("utf-8")
    return [path for name in output.split("\0") if name and (path := ROOT / name).is_file()]


def texts_in(path: Path) -> list[tuple[str, str]]:
    """返回 [(位置, 文字)]。Office 文件逐个部件去掉标签，防止一个词被拆在几个节点里。"""
    data = path.read_bytes()
    if path.suffix.lower() in {".docx", ".xlsx", ".pptx"}:
        parts = []
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for name in archive.namelist():
                if name.endswith((".xml", ".rels")) and "theme" not in name:
                    parts.append((name, re.sub(r"<[^>]+>", "", archive.read(name).decode("utf-8", "ignore"))))
        return parts
    if b"\0" in data[:4096]:
        return []
    return [("", data.decode("utf-8", "replace"))]


def check_text(label: str, text: str, terms: list[str]) -> list[str]:
    problems = []
    for number, line in enumerate(text.splitlines() or [text], 1):
        for name, pattern, fix in RULES:
            if pattern.search(line):
                problems.append(f"{label}:{number}: {name}。{fix}")
        if any(term in line for term in terms):
            problems.append(f"{label}:{number}: 命中 .private-terms 里的词。换成虚构内容")
    return problems


def check_skill(folder: Path) -> list[str]:
    problems = []
    skill = folder / "SKILL.md"
    label = folder.name
    if not skill.is_file():
        return [f"{label}: 缺少 SKILL.md"]
    text = skill.read_text(encoding="utf-8")
    name = re.search(r"(?m)^name: *(\S+)$", text)
    description = re.search(r"(?m)^description: *(.+)$", text)
    if not name or name.group(1) != folder.name:
        problems.append(f"{label}/SKILL.md: name 要和目录名一致")
    if not description or len(description.group(1)) > 1024:
        problems.append(f"{label}/SKILL.md: description 必填，且不超过 1024 字")
    for doc in [skill, *folder.glob("references/*.md")]:
        body = doc.read_text(encoding="utf-8")
        for match in RESOURCE_RE.finditer(body):
            if not (folder / match.group(1)).exists():
                problems.append(f"{label}/{doc.name}: 引用的 {match.group(1)} 不存在")
        for match in OUTSIDE_SKILL_RE.finditer(body):
            problems.append(f"{label}/{doc.name}: {match.group(0)} 指向 Skill 目录外，单独安装时找不到")
    return problems


def check_marketplace(skill_folders: list[Path]) -> list[str]:
    """插件清单要列全 skills/ 下的每个 Skill，列出的路径都要存在。"""
    label = MARKETPLACE.relative_to(ROOT).as_posix()
    if not MARKETPLACE.is_file():
        return [f"{label}: 缺少插件市场清单"]
    try:
        data = json.loads(MARKETPLACE.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        return [f"{label}: 不是合法 JSON（{error}）"]
    listed = set()
    problems = []
    for plugin in data.get("plugins", []):
        base = ROOT / str(plugin.get("source", "./"))  # skills 路径相对插件的 source 目录
        for entry in plugin.get("skills", []):
            path = (base / entry).resolve()
            if not (path / "SKILL.md").is_file():
                problems.append(f"{label}: {entry} 不是 Skill 目录")
            listed.add(path)
    for folder in skill_folders:
        if folder.resolve() not in listed:
            problems.append(f"{label}: 没有列出 skills/{folder.name}，插件装不上它")
    return problems


def main() -> int:
    terms = []
    if TERMS_FILE.is_file():
        terms = [line.strip() for line in TERMS_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]
    problems = []
    for path in repo_files():
        if path in {SELF, TERMS_FILE}:
            continue
        for part, text in texts_in(path):
            label = path.relative_to(ROOT).as_posix() + (f"!{part}" if part else "")
            problems += check_text(label, text, terms)
        if path.name == "local-rules.md":
            problems.append(f"{path.relative_to(ROOT).as_posix()}: 单位自己的规定只留在本机，不能提交")
    skill_folders = [folder for folder in sorted((ROOT / "skills").iterdir()) if folder.is_dir()]
    for folder in skill_folders:
        problems += check_skill(folder)
    problems += check_marketplace(skill_folders)
    for problem in problems:
        print(problem)
    print(f"发现 {len(problems)} 处问题" if problems else "公开内容检查通过")
    return 1 if problems else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
