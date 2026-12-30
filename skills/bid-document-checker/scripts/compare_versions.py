#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""比对投标文件的两个版本，列出文字、图片、目录和页面差异，供差异复验使用。

只报告差异，不判断差异是否合理。PDF 每页按图像再比一次（含签章控件层），
扫描页、盖章页换图也能看出来；字号、行距这类细小格式改动仍要另看页面。

退出码：0 比对完成；1 结果已输出，但 PDF 图像比对受限（缺 pypdfium2 等），
扫描页的变化看不出来；2 参数或文件错误。
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import logging
import re
import sys
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

from lxml import etree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_guard import ensure_safe_outputs  # noqa: E402

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
HEADER_FOOTER_RE = re.compile(r"word/(?:header|footer)\d*\.xml")
# 页面图像比对：裁掉上下页眉页脚带（页码后移不算改动），缩成小灰度图再分级，
# 带签章控件的页另按整页再比一次，页底的章才不会被裁掉。
# 抗锯齿造成的个别像素差异不算改动。
VISUAL_BAND = 0.06
VISUAL_SIZE = (96, 136)
VISUAL_LEVELS = 16
VISUAL_CELL_DELTA = 2
VISUAL_CHANGED_RATIO = 0.001
SEAL_SUBTYPES = {"/Widget", "/Stamp"}
PAGE_NUMBER_RE = re.compile(r"第\s*\d+\s*页(?:\s*[，,]?\s*共\s*\d+\s*页)?")


def file_ref(path: Path) -> dict[str, str]:
    return {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def docx_snapshot(path: Path) -> dict:
    """目录在 sdt 内，页码变化单独统计，不混进正文差异。"""
    with ZipFile(path) as archive:
        root = etree.fromstring(archive.read("word/document.xml"))
        media = {name: hashlib.sha256(archive.read(name)).hexdigest()
                 for name in archive.namelist() if name.startswith("word/media/")}
        header_footer = [
            f"[{name.split('/')[-1]}] {text}"
            for name in sorted(n for n in archive.namelist() if HEADER_FOOTER_RE.fullmatch(n))
            for text in paragraph_texts(etree.fromstring(archive.read(name)))
        ]
    body: list[str] = []
    toc: list[str] = []
    for paragraph in root.iter(f"{W}p"):
        text = "".join(node.text or "" for node in paragraph.iter(f"{W}t"))
        if text.strip():
            in_toc = any(parent.tag == f"{W}sdt" for parent in paragraph.iterancestors())
            (toc if in_toc else body).append(text)
    page_breaks = len(list(root.iter(f"{W}pageBreakBefore"))) + sum(
        node.get(f"{W}type") == "page" for node in root.iter(f"{W}br"))
    structure = {"tables": len(list(root.iter(f"{W}tbl"))), "drawings": len(list(root.iter(f"{W}drawing"))),
                 "sections": len(list(root.iter(f"{W}sectPr"))), "page_breaks": page_breaks}
    return {"body": body, "toc": toc, "header_footer": header_footer, "media": media, "structure": structure}


def paragraph_texts(root) -> list[str]:
    texts = ("".join(node.text or "" for node in p.iter(f"{W}t")) for p in root.iter(f"{W}p"))
    return [text for text in texts if text.strip()]


def changed_lines(old: list[str], new: list[str]) -> list[str]:
    diff = difflib.unified_diff(old, new, lineterm="", n=0)
    return [line for line in diff if not line.startswith(("---", "+++", "@@"))]


def compare_docx(old_path: Path, new_path: Path) -> tuple[dict, list[str]]:
    old, new = docx_snapshot(old_path), docx_snapshot(new_path)
    body = changed_lines(old["body"], new["body"])
    toc = changed_lines(old["toc"], new["toc"])
    header_footer = changed_lines(old["header_footer"], new["header_footer"])
    old_media, new_media = Counter(old["media"].values()), Counter(new["media"].values())
    result = {
        "body_change_lines": len(body),
        "toc_change_lines": len(toc),
        "header_footer_change_lines": len(header_footer),
        "media_added": sorted(n for n, h in new["media"].items() if h in (new_media - old_media)),
        "media_removed": sorted(n for n, h in old["media"].items() if h in (old_media - new_media)),
        "structure": {"old": old["structure"], "new": new["structure"]},
    }
    return result, ["# DOCX 正文", *body, "# DOCX 目录", *toc, "# DOCX 页眉页脚", *header_footer]


def page_key(text: str) -> str:
    """去掉页码、目录点线和空白，页码后移和点线长短不算改动。"""
    return re.sub(r"\s+|[.·…]{3,}", "", PAGE_NUMBER_RE.sub("", text))


def affected_pages(old_keys: list[str], new_keys: list[str]) -> list[int]:
    """新版中文字和旧版对不上的页（从 1 起）。"""
    matcher = difflib.SequenceMatcher(None, old_keys, new_keys, autojunk=False)
    pages: list[int] = []
    for tag, _, _, start, end in matcher.get_opcodes():
        if tag in ("replace", "insert"):
            pages.extend(range(start + 1, end + 1))
    return pages


def footer_gaps(pages: list[str]) -> list[int]:
    """第 2 页起，页面文字里没有「第 N 页」的页。"""
    return [n for n, text in enumerate(pages, 1)
            if n > 1 and not re.search(rf"第\s*{n}\s*页", text)]


def body_lines(page: str, repeated: set[str]) -> list[str]:
    keys = (page_key(line) for line in page.splitlines())
    return [key for key in keys if key and key not in repeated]


def repeated_lines(pages: list[str]) -> set[str]:
    """页眉页脚：超过一半页面都出现的行。只有一页时看不出哪些是页眉页脚，全部当正文。"""
    if len(pages) < 2:
        return set()
    counts = Counter(key for page in pages for key in set(body_lines(page, set())))
    return {key for key, count in counts.items() if count > len(pages) / 2}


def page_keys(pages: list[str]) -> list[str]:
    repeated = repeated_lines(pages)
    return ["".join(body_lines(page, repeated)) for page in pages]


def sentences(pages: list[str]) -> list[str]:
    """按句切开全文。不同工具导出的换行和分页不同，按句比才能看出文字是否一致。"""
    text = "".join(page_keys(pages))
    return [part for part in re.split(r"(?<=[。；！？])", text) if part]


def pdf_pages(path: Path) -> list[str]:
    from pypdf import PdfReader
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    return [page.extract_text() or "" for page in PdfReader(str(path)).pages]


class PageImage(bytes):
    """裁掉页眉页脚带的分级像素；带签章控件的页另存整页像素。"""

    full: bytes = b""
    sealed: bool = False


def shrink(image) -> bytes:
    step = 256 // VISUAL_LEVELS
    return bytes(value // step for value in image.resize(VISUAL_SIZE).tobytes())


def sealed_pages(path: Path) -> set[int]:
    """带签章控件或图章批注的页，从 0 起。"""
    from pypdf import PdfReader
    return {index for index, page in enumerate(PdfReader(str(path)).pages)
            if any(item.get_object().get("/Subtype") in SEAL_SUBTYPES for item in page.get("/Annots") or [])}


def page_images(path: Path) -> list[PageImage]:
    """每页一张小灰度图（分级后的像素），渲染时画出签章控件层。"""
    import pypdfium2 as pdfium
    sealed = sealed_pages(path)
    document = pdfium.PdfDocument(str(path))
    try:
        document.init_forms()  # 不先 init_forms，独立控件形式的印章不会画出来
        images = []
        for index in range(len(document)):
            page = document[index]
            bitmap = page.render(scale=0.5, may_draw_forms=True, grayscale=True)
            image = bitmap.to_pil().convert("L")
            width, height = image.size
            band = int(height * VISUAL_BAND)
            pixels = PageImage(shrink(image.crop((0, band, width, height - band))))
            pixels.full, pixels.sealed = shrink(image), index in sealed
            images.append(pixels)
            page.close()
        return images
    finally:
        document.close()


def image_changed(old: bytes, new: bytes) -> bool:
    if pixels_changed(old, new):
        return True
    # 任一版带签章控件，就把页眉页脚带也比上；页码变了会多报一页，不会漏掉章。
    if getattr(old, "sealed", False) or getattr(new, "sealed", False):
        return pixels_changed(old.full, new.full)
    return False


def pixels_changed(old: bytes, new: bytes) -> bool:
    if len(old) != len(new):
        return True
    differing = sum(abs(a - b) >= VISUAL_CELL_DELTA for a, b in zip(old, new))
    return differing > len(old) * VISUAL_CHANGED_RATIO


def realign(old_images: list[bytes], new_images: list[bytes], window: int = 3) -> list[int]:
    """逐页配对一段文字相同（多为无文字扫描页）的页；对不上时向前看几页，
    找出插入或删除的页再继续配对。返回该段内图像变了的新版页序号（从 0 起）。"""
    changed: list[int] = []
    i = j = 0
    while j < len(new_images):
        if i < len(old_images) and not image_changed(old_images[i], new_images[j]):
            i, j = i + 1, j + 1
            continue
        # 剩余页数相同按原位替换处理；新版多出页才找插入，旧版多出页才找删除。
        surplus = (len(new_images) - j) - (len(old_images) - i)
        inserted = next((k for k in range(1, min(window, surplus) + 1) if i < len(old_images)
                         and not image_changed(old_images[i], new_images[j + k])), None) if surplus > 0 else None
        deleted = next((k for k in range(1, min(window, -surplus) + 1)
                        if not image_changed(old_images[i + k], new_images[j])), None) if surplus < 0 else None
        if inserted is not None:
            changed.extend(range(j, j + inserted))
            j += inserted
        elif deleted is not None:
            i += deleted
        else:
            changed.append(j)
            i, j = i + 1, j + 1
    return changed


def visual_affected_pages(old_keys: list[str], new_keys: list[str], old_images: list[bytes], new_images: list[bytes]) -> list[int]:
    """图像变了的新版页（从 1 起）。先按文字对齐；文字相同的段（包括连续扫描页）再逐页比图像。"""
    matcher = difflib.SequenceMatcher(None, old_keys, new_keys, autojunk=False)
    pages: list[int] = []
    segment: list[int] | None = None  # 待逐页比图像的连续段 [old_start, old_end, new_start, new_end]

    def flush() -> None:
        if segment:
            changed = realign(old_images[segment[0]:segment[1]], new_images[segment[2]:segment[3]])
            pages.extend(segment[2] + offset + 1 for offset in changed)

    for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes():
        # 文字相同的段，以及只涉及无文字页的增删改，并入同一段按图像重新对齐。
        image_only = not any(old_keys[old_start:old_end]) and not any(new_keys[new_start:new_end])
        if tag == "equal" or image_only:
            if segment is None:
                segment = [old_start, old_end, new_start, new_end]
            else:
                segment[1], segment[3] = old_end, new_end
            continue
        flush()
        segment = None
        pages.extend(range(new_start + 1, new_end + 1))
    flush()
    return sorted(set(pages))


def compare_pdf(old_path: Path, new_path: Path) -> tuple[dict, list[str]]:
    old, new = pdf_pages(old_path), pdf_pages(new_path)
    diff = changed_lines(sentences(old), sentences(new))
    old_keys, new_keys = page_keys(old), page_keys(new)
    # 无文字页（扫描件）文字对不出差异，交给图像比对，不进文字结果。
    image_only = [n for n, key in enumerate(new_keys, 1) if not key]
    text_pages = [n for n in affected_pages(old_keys, new_keys) if n not in image_only]
    header_footer = changed_lines(sorted(repeated_lines(old)), sorted(repeated_lines(new)))
    result = {
        "old_pages": len(old),
        "new_pages": len(new),
        "text_affected_new_pages": text_pages,
        "image_only_new_pages": image_only,
        "text_change_lines": len(diff),
        "header_footer_change_lines": len(header_footer),
        "footer_gaps": footer_gaps(new),
    }
    try:
        old_images, new_images = page_images(old_path), page_images(new_path)
    except Exception as exc:  # noqa: BLE001 - 渲染不了时如实标受限
        result["visual_compare"] = f"unavailable: {type(exc).__name__}: {exc}"
        result["visual_affected_new_pages"] = []
        result["affected_new_pages"] = sorted(set(text_pages) | set(image_only))
    else:
        visual_pages = visual_affected_pages(old_keys, new_keys, old_images, new_images)
        result["visual_compare"] = "done"
        result["visual_affected_new_pages"] = visual_pages
        result["affected_new_pages"] = sorted(set(text_pages) | set(visual_pages))
    return result, ["# PDF 文字", *diff, "# PDF 页眉页脚", *header_footer]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old-docx", type=Path)
    parser.add_argument("--new-docx", type=Path)
    parser.add_argument("--old-pdf", type=Path)
    parser.add_argument("--new-pdf", type=Path)
    parser.add_argument("--json-out", type=Path)
    parser.add_argument("--diff-out", type=Path)
    args = parser.parse_args()
    pairs = [(args.old_docx, args.new_docx), (args.old_pdf, args.new_pdf)]
    if not any(all(pair) for pair in pairs) or any(bool(a) != bool(b) for a, b in pairs):
        parser.error("至少提供一组完整的 --old-docx/--new-docx 或 --old-pdf/--new-pdf")
    missing = [str(p) for pair in pairs for p in pair if p and not p.is_file()]
    if missing:
        print("ERROR: 文件不存在：" + "、".join(missing))
        return 2
    try:
        ensure_safe_outputs([args.json_out, args.diff_out], [p for pair in pairs for p in pair])
    except ValueError as exc:
        parser.error(str(exc))
    result: dict = {}
    diff: list[str] = []
    if args.old_docx:
        result["docx"], lines = compare_docx(args.old_docx, args.new_docx)
        result["docx"].update(old=file_ref(args.old_docx), new=file_ref(args.new_docx))
        diff += lines
    if args.old_pdf:
        result["pdf"], lines = compare_pdf(args.old_pdf, args.new_pdf)
        result["pdf"].update(old=file_ref(args.old_pdf), new=file_ref(args.new_pdf))
        diff += lines
    text = json.dumps(result, ensure_ascii=False, indent=2)
    for path in (args.json_out, args.diff_out):
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
    if args.json_out:
        args.json_out.write_text(text + "\n", encoding="utf-8")
    if args.diff_out:
        args.diff_out.write_text("\n".join(diff) + "\n", encoding="utf-8")
    print(text)
    if "pdf" in result and result["pdf"]["visual_compare"] != "done":
        print("WARN: PDF 图像比对受限，扫描页和盖章页的变化看不出来：" + result["pdf"]["visual_compare"], file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    # Windows 管道默认不是 UTF-8，中文和 ★ 会乱码或报错。
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
