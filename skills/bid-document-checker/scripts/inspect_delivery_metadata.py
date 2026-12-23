#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Inspect DOCX/PDF delivery metadata without modifying the source file."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path
from typing import Iterable
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_guard import ensure_safe_outputs  # noqa: E402


SCHEMA_VERSION = "1.0"
ORG_RE = re.compile(r"(?:有限公司|有限责任公司|集团|投标人|供应商|协同单位)")
PROJECT_RE = re.compile(r"(?:项目|标书|投标文件|招标文件)")
VERSION_RE = re.compile(r"(?:历史|旧版|最终版|终版|定稿|v\d+(?:\.\d+)*)", re.I)
PATH_RE = re.compile(r"(?:[A-Za-z]:\\|/Users/|/home/|\\\\)")
# Word 自带的默认模板，几乎每个文件都有，不算痕迹。
DEFAULT_TEMPLATE_RE = re.compile(r"(?i)^normal(?:email)?(?:\.dot[mx]?)?$")
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
CONTENT_PART_RE = re.compile(r"word/(?:document|header\d*|footer\d*|footnotes|endnotes)\.xml")
REVISION_TAGS = {
    "ins", "del", "moveFrom", "moveTo",
    "rPrChange", "pPrChange", "sectPrChange", "tblPrChange", "tcPrChange", "trPrChange",
}


def normalize(value: str) -> str:
    return re.sub(r"[\s\-_/\\（）()【】\[\]·.]+", "", value).lower()


def masked(value: str) -> str:
    compact = re.sub(r"\s+", " ", value).strip()
    if not compact:
        return ""
    if len(compact) <= 4:
        return compact[0] + "***"
    return compact[:2] + "***" + compact[-2:]


def value_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def xml_values(data: bytes) -> list[tuple[str, str]]:
    root = ET.fromstring(data)
    values: list[tuple[str, str]] = []
    for element in root.iter():
        text = (element.text or "").strip()
        if text:
            values.append((local_name(element.tag), text))
    return values


def docx_metadata(path: Path) -> list[tuple[str, str]]:
    values: list[tuple[str, str]] = []
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        for member, prefix in (
            ("docProps/core.xml", "core"),
            ("docProps/app.xml", "app"),
        ):
            if member in names:
                values.extend((f"{prefix}.{name}", value) for name, value in xml_values(archive.read(member)))

        if "docProps/custom.xml" in names:
            root = ET.fromstring(archive.read("docProps/custom.xml"))
            for prop in root:
                prop_name = prop.attrib.get("name", "unnamed")
                text = " ".join((child.text or "").strip() for child in prop if (child.text or "").strip())
                if text:
                    values.append((f"custom.{prop_name}", text))

        if "word/settings.xml" in names:
            root = ET.fromstring(archive.read("word/settings.xml"))
            if any(local_name(element.tag) == "trackRevisions" for element in root.iter()):
                values.append(("word.trackRevisions", "enabled"))
            attached_ids = [
                next((value for key, value in element.attrib.items() if local_name(key) == "id"), "")
                for element in root.iter()
                if local_name(element.tag) == "attachedTemplate"
            ]
            if any(attached_ids) and "word/_rels/settings.xml.rels" in names:
                rel_root = ET.fromstring(archive.read("word/_rels/settings.xml.rels"))
                targets = {
                    rel.attrib.get("Id", ""): rel.attrib.get("Target", "")
                    for rel in rel_root
                }
                for rel_id in attached_ids:
                    if targets.get(rel_id):
                        values.append(("word.attachedTemplate", targets[rel_id]))

        values.extend(body_traces(archive, names))
    return values


def body_traces(archive: zipfile.ZipFile, names: set[str]) -> list[tuple[str, str]]:
    """正文、页眉页脚、脚注尾注里的未接受修订和隐藏文字。批注只认真实批注条目。"""
    revisions = 0
    hidden: list[str] = []
    authors: set[str] = set()
    for member in sorted(name for name in names if CONTENT_PART_RE.fullmatch(name)):
        root = ET.fromstring(archive.read(member))
        for element in root.iter():
            name = local_name(element.tag)
            if name in REVISION_TAGS:
                revisions += 1
                author = next((value for key, value in element.attrib.items() if local_name(key) == "author"), "")
                if author:
                    authors.add(author)
            elif name == "r":
                props = next((child for child in element if local_name(child.tag) == "rPr"), None)
                if props is None or not any(local_name(child.tag) == "vanish" and child.attrib.get(f"{{{W_NS}}}val", "true") not in {"0", "false"} for child in props):
                    continue
                text = "".join(node.text or "" for node in element.iter() if local_name(node.tag) == "t").strip()
                if text:
                    hidden.append(text)
    values: list[tuple[str, str]] = []
    if revisions:
        values.append(("word.revisions", f"{revisions} 处；作者 " + "、".join(sorted(authors)) if authors else f"{revisions} 处"))
    if hidden:
        values.append(("word.hiddenText", "；".join(hidden)))
    if "word/comments.xml" in names:
        root = ET.fromstring(archive.read("word/comments.xml"))
        count = sum(local_name(element.tag) == "comment" for element in root.iter())
        if count:
            values.append(("word.comments", f"{count} 条"))
    return values


def pdf_metadata(path: Path) -> list[tuple[str, str]]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("pypdf 不可用，PDF 元数据检查受限") from exc
    reader = PdfReader(str(path))
    metadata = reader.metadata or {}
    values = [(f"pdf.{str(key).lstrip('/')}", str(value)) for key, value in metadata.items() if value not in (None, "")]
    return values + xmp_metadata(reader)


def xmp_metadata(reader: object) -> list[tuple[str, str]]:
    """XMP 里的作者、标题等常和 Info 字典不同步，要单独看。"""
    try:
        xmp = reader.xmp_metadata  # type: ignore[attr-defined]
    except Exception as exc:  # noqa: BLE001 - 损坏的 XMP 记为受限
        return [("xmp.unreadable", str(exc) or "XMP 无法解析")]
    if xmp is None:
        return []
    values: list[tuple[str, str]] = []
    fields = (
        ("xmp.author", "dc_creator"),
        ("xmp.title", "dc_title"),
        ("xmp.subject", "dc_description"),
        ("xmp.keywords", "pdf_keywords"),
        ("xmp.producer", "pdf_producer"),
        ("xmp.creatortool", "xmp_creator_tool"),
    )
    for field, attribute in fields:
        try:
            raw = getattr(xmp, attribute)
        except Exception:  # noqa: BLE001
            continue
        items = raw.values() if isinstance(raw, dict) else (raw if isinstance(raw, list) else [raw])
        for item in items:
            if item not in (None, ""):
                values.append((field, str(item)))
    return values


def contains_expected(value: str, expected: str | list[str]) -> bool:
    """expected 可以是多个标识（如项目名称和项目编号），命中任一个即算一致。"""
    candidates = [expected] if isinstance(expected, str) else expected
    return any(item and normalize(item) in normalize(value) for item in candidates)


def classify(field: str, value: str, expected_project: str | list[str], expected_bidder: str) -> tuple[str, str] | None:
    lowered = field.lower()
    if field == "xmp.unreadable":
        return ("limited", "PDF XMP 元数据无法解析，XMP 部分未检查")
    if lowered.endswith(("application", "appversion", "producer", "creator", "creatortool")) and not lowered.endswith("core.creator"):
        return ("info", "生成应用信息，仅留审计记录")
    if lowered.endswith(("revision", "totaltime")):
        return ("info", "保存次数或编辑时长，仅留审计记录")
    if field == "word.revisions":
        return ("P1", "正文、页眉页脚或脚注中有未接受的修订")
    if field == "word.hiddenText":
        other_project = PROJECT_RE.search(value) and not contains_expected(value, expected_project)
        other_org = ORG_RE.search(value) and not contains_expected(value, expected_bidder)
        if other_project or other_org:
            return ("P0", "隐藏文字中出现其他项目或组织痕迹")
        return ("P1", "正文中有隐藏文字")
    if "template" in lowered and not PATH_RE.search(value) and DEFAULT_TEMPLATE_RE.match(value.strip()):
        return None

    if lowered.endswith("company"):
        if contains_expected(value, expected_bidder):
            return None
        return ("P0", "公司属性与预期投标人不一致，存在其他投标人或协同单位痕迹")

    project_bound = any(token in lowered for token in ("title", "subject", "template", "custom."))
    if any(lowered.endswith(token) for token in ("title", "subject")) and contains_expected(value, expected_project):
        return None
    if project_bound and PROJECT_RE.search(value) and not contains_expected(value, expected_project):
        return ("P0", "项目绑定属性与预期项目不一致，存在历史或其他项目痕迹")
    if ORG_RE.search(value) and not contains_expected(value, expected_bidder):
        return ("P0", "属性中出现与预期投标人不一致的组织痕迹")

    if field == "word.comments":
        return ("P1", "文档包含批注")
    if field == "word.trackRevisions":
        return ("P1", "文档开启了修订跟踪，后续编辑会留下修订痕迹")
    if "template" in lowered:
        return ("P1", "文档保留模板路径或模板名称")
    if lowered.startswith("custom."):
        return ("P1", "文档保留非必要自定义属性")
    if any(token in lowered for token in ("creator", "lastmodifiedby", "author", "manager")):
        if contains_expected(value, expected_bidder):
            return None
        return ("P1", "文档保留个人用户名、作者或最后保存者信息")
    if any(token in lowered for token in ("keywords", "description", "category", "contentstatus")):
        return ("P1", "文档保留非必要描述属性")
    if VERSION_RE.search(value) or PATH_RE.search(value):
        return ("P1", "属性中出现历史版本或本机路径痕迹")
    if lowered.endswith(("title", "subject")) and value:
        if contains_expected(value, expected_project):
            return None
        return ("P1", "标题或主题属性与预期项目无法确认一致")
    return None


def inspect(path: Path, expected_project: str | list[str], expected_bidder: str) -> tuple[dict[str, object], int]:
    suffix = path.suffix.lower()
    base: dict[str, object] = {
        "schema_version": SCHEMA_VERSION,
        "file": {"name": path.name, "sha256": file_hash(path) if path.is_file() else ""},
        "status": "clean",
        "counts": {"P0": 0, "P1": 0, "info": 0, "limited": 0},
        "findings": [],
        "limitations": [],
    }
    try:
        if suffix == ".docx":
            values = docx_metadata(path)
            base["file"]["type"] = "docx"  # type: ignore[index]
        elif suffix == ".pdf":
            values = pdf_metadata(path)
            base["file"]["type"] = "pdf"  # type: ignore[index]
        else:
            raise RuntimeError("仅支持 DOCX 或 PDF")
    except Exception as exc:
        base["status"] = "limited"
        base["limitations"] = [str(exc)]
        return base, 2

    findings: list[dict[str, str]] = []
    counts = {"P0": 0, "P1": 0, "info": 0, "limited": 0}
    for field, value in values:
        classification = classify(field, value, expected_project, expected_bidder)
        if not classification:
            continue
        level, reason = classification
        counts[level] += 1
        findings.append(
            {
                "field": field,
                "level": level,
                "value_preview": masked(value),
                "value_sha256": value_hash(value),
                "reason": reason,
            }
        )

    base["counts"] = counts
    base["findings"] = findings
    base["limitations"] = [item["reason"] for item in findings if item["level"] == "limited"]
    if counts["P0"] or counts["P1"]:
        base["status"] = "blocked"
        return base, 1
    if counts["limited"]:
        base["status"] = "limited"
        return base, 2
    return base, 0


def emit(payload: dict[str, object], json_out: str | None) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if json_out:
        destination = Path(json_out)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(text, encoding="utf-8")
    print(text, end="")


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", required=True, help="DOCX or PDF delivery file")
    parser.add_argument("--expected-project", required=True, action="append",
                        help="Expected project name or number; repeat to pass both")
    parser.add_argument("--expected-bidder", required=True, help="Expected bidder name")
    parser.add_argument("--json-out", help="Optional JSON output path")
    args = parser.parse_args(argv)
    try:
        ensure_safe_outputs([args.json_out], [args.file])
    except ValueError as exc:
        parser.error(str(exc))
    payload, code = inspect(Path(args.file), args.expected_project, args.expected_bidder)
    emit(payload, args.json_out)
    return code


if __name__ == "__main__":
    # Windows 管道默认不是 UTF-8，中文和 ★ 会乱码或报错。
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8")
    sys.exit(main())
