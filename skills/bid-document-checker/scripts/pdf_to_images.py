#!/usr/bin/env python3
"""把 PDF 证明材料转成图片，连电子签章层一起画。

有些 PDF 的章是单独的签章控件，不在页面内容里，普通渲染不画，图上就没有章。
输出每页的图片和签章层情况。带签章层的页，转完要和原件并排核对章、签名和日期。

用法：pdf_to_images.py <文件.pdf> [...] --out-dir <目录> [--dpi 200] [--pages 1,3] [--name 文件名]
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

import pypdfium2 as pdfium
from PIL import ImageChops
from pypdf import PdfReader

SEAL_SUBTYPES = {"/Widget", "/Stamp"}


def seal_layers(path: Path) -> dict[int, int]:
    """每页的签章层数量，页码从 1 起。"""
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    layers: dict[int, int] = {}
    for number, page in enumerate(PdfReader(str(path)).pages, 1):
        count = sum(a.get_object().get("/Subtype") in SEAL_SUBTYPES for a in page.get("/Annots") or [])
        if count:
            layers[number] = count
    return layers


def convert(path: Path, out_dir: Path, dpi: int = 200, pages: list[int] | None = None, name: str | None = None) -> dict:
    layers = seal_layers(path)
    scale = dpi / 72
    with_forms = pdfium.PdfDocument(str(path))
    with_forms.init_forms()
    bare = pdfium.PdfDocument(str(path))
    total = len(with_forms)
    numbers = pages or list(range(1, total + 1))
    outside = [n for n in numbers if not 1 <= n <= total]
    if outside:
        raise ValueError(f"{path.name} 只有 {total} 页，没有第 {outside} 页")
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = name or path.stem
    outputs, invisible = [], []
    for number in numbers:
        image = with_forms[number - 1].render(scale=scale, may_draw_forms=True).to_pil().convert("RGB")
        if number in layers:
            plain = bare[number - 1].render(scale=scale, may_draw_forms=False, draw_annots=False).to_pil().convert("RGB")
            if ImageChops.difference(image, plain).getbbox() is None:
                invisible.append(number)
        target = out_dir / (f"{stem}.png" if total == 1 else f"{stem}_{number:02d}.png")
        image.save(target)
        outputs.append(str(target))
    return {"source": str(path), "pages": total, "images": outputs,
            "seal_pages": {str(k): v for k, v in layers.items() if k in numbers},
            "seal_not_visible": invisible}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdfs", nargs="+", type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--dpi", type=int, default=200)
    parser.add_argument("--pages", help="页码，逗号分隔，默认全部")
    parser.add_argument("--name", help="输出文件名（不含扩展名），只能用于单个 PDF")
    args = parser.parse_args()
    if args.name and len(args.pdfs) > 1:
        parser.error("--name 只能用于单个 PDF")
    pages = [int(x) for x in args.pages.split(",")] if args.pages else None
    results = []
    for path in args.pdfs:
        if not path.is_file():
            print(f"ERROR: 文件不存在：{path}")
            return 2
        try:
            results.append(convert(path, args.out_dir, args.dpi, pages, args.name))
        except ValueError as exc:
            print(f"ERROR: {exc}")
            return 2
    print(json.dumps(results, ensure_ascii=False, indent=2))
    sealed = [r for r in results if r["seal_pages"]]
    if sealed:
        print(f"提示：{len(sealed)} 份 PDF 有签章层，转完和原件并排核对章、签名和日期。")
    for result in results:
        if result["seal_not_visible"]:
            print(f"提示：{result['source']} 第 {result['seal_not_visible']} 页的签章层没有可见内容，看原件是否本来就是不可见签名。")
    return 0


if __name__ == "__main__":
    # Windows 管道默认不是 UTF-8，中文和 ★ 会乱码或报错。
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
