import importlib.util
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import docx
from docx.oxml import OxmlElement
from PIL import Image, ImageDraw

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "compare_versions.py"
spec = importlib.util.spec_from_file_location("compare_versions", SCRIPT)
compare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compare)


def picture(color):
    buffer = io.BytesIO()
    Image.new("RGB", (20, 20), color).save(buffer, "PNG")
    buffer.seek(0)
    return buffer


def make_docx(path, body, toc, color):
    d = docx.Document()
    sdt, content = OxmlElement("w:sdt"), OxmlElement("w:sdtContent")
    entry = d.add_paragraph(toc)._p
    content.append(entry)
    sdt.append(content)
    d.element.body.insert(0, sdt)
    for text in body:
        d.add_paragraph(text)
    d.add_paragraph().add_run().add_picture(picture(color))
    d.save(path)


class DocxCompareTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.old = Path(self.tmp.name) / "old.docx"
        self.new = Path(self.tmp.name) / "new.docx"

    def test_body_toc_and_media_reported_separately(self):
        make_docx(self.old, ["甲", "乙"], "方案 ... 5", "white")
        make_docx(self.new, ["甲", "乙改"], "方案 ... 6", "black")
        result, diff = compare.compare_docx(self.old, self.new)
        self.assertEqual(result["body_change_lines"], 2)
        self.assertEqual(result["toc_change_lines"], 2)
        self.assertEqual(len(result["media_added"]), 1)
        self.assertEqual(len(result["media_removed"]), 1)
        self.assertIn("+乙改", diff)

    def test_toc_only_change_leaves_body_clean(self):
        make_docx(self.old, ["甲"], "方案 ... 5", "white")
        make_docx(self.new, ["甲"], "方案 ... 6", "white")
        result, _ = compare.compare_docx(self.old, self.new)
        self.assertEqual(result["body_change_lines"], 0)
        self.assertEqual(result["toc_change_lines"], 2)
        self.assertEqual(result["media_added"], [])

    def test_header_footer_change_reported(self):
        make_docx(self.old, ["甲"], "目录", "white")
        d = docx.Document(self.old)
        d.sections[0].footer.paragraphs[0].text = "旧项目名称"
        d.save(self.old)
        d.sections[0].footer.paragraphs[0].text = "新项目名称"
        d.save(self.new)
        result, diff = compare.compare_docx(self.old, self.new)
        self.assertEqual(result["body_change_lines"], 0)
        self.assertEqual(result["header_footer_change_lines"], 2)
        self.assertIn("+[footer1.xml] 新项目名称", diff)

    def test_page_breaks_counted(self):
        make_docx(self.old, ["甲"], "目录", "white")
        d = docx.Document(self.old)
        d.paragraphs[-2].paragraph_format.page_break_before = True
        d.save(self.new)
        result, _ = compare.compare_docx(self.old, self.new)
        self.assertEqual(result["body_change_lines"], 0)
        structure = result["structure"]
        self.assertEqual(structure["new"]["page_breaks"], structure["old"]["page_breaks"] + 1)


class PageCompareTest(unittest.TestCase):
    def test_shifted_page_numbers_are_not_changes(self):
        old = [compare.page_key(t) for t in ("内容甲 第 5 页", "内容乙 第 6 页")]
        new = [compare.page_key(t) for t in ("内容甲\n第 6 页", "内容乙 第 7 页")]
        self.assertEqual(compare.affected_pages(old, new), [])

    def test_inserted_and_replaced_pages(self):
        self.assertEqual(compare.affected_pages(["a", "b", "c"], ["a", "x", "b", "c"]), [2])
        self.assertEqual(compare.affected_pages(["a", "b"], ["a", "y"]), [2])

    def test_header_and_line_breaks_ignored_between_exporters(self):
        old = ["项目甲\n第一句。第二\n句。\n第 2 页", "项目甲\n第三句。\n第 3 页", "项目甲\n第四句。\n第 4 页"]
        new = ["项目甲\n第一句。\n第二句。第三句。\n第 2 页", "项目甲\n第四句。\n第 3 页", "项目甲\n第 4 页"]
        self.assertEqual(compare.sentences(old), compare.sentences(new))
        self.assertEqual(compare.page_keys(old)[0], "第一句。第二句。")

    def test_changed_sentence_is_listed(self):
        old = ["项目甲\n第一句。第二句。", "项目甲\n第三句。"]
        new = ["项目甲\n第一句。第二句改。", "项目甲\n第三句。"]
        self.assertEqual(compare.changed_lines(compare.sentences(old), compare.sentences(new)), ["-第二句。", "+第二句改。"])

    def test_single_page_text_is_not_mistaken_for_header(self):
        old, new = ["投标总价：1000000元\n投标人：示例"], ["投标总价：1800000元\n投标人：示例"]
        self.assertEqual(compare.affected_pages(compare.page_keys(old), compare.page_keys(new)), [1])

    def test_footer_gaps(self):
        self.assertEqual(compare.footer_gaps(["封面", "第 2 页", "没有页码", "第 4 页"]), [3])


def scanned_pdf(path, marks):
    """每页一张无文字的“扫描图”，marks 为 None 表示空白页，否则在该位置画一个章。"""
    pages = []
    for mark in marks:
        image = Image.new("RGB", (595, 842), "white")
        if mark is not None:
            x, y = mark
            ImageDraw.Draw(image).ellipse((x, y, x + 120, y + 120), fill=(200, 0, 0))
        pages.append(image)
    pages[0].save(path, save_all=True, append_images=pages[1:], resolution=72)


class VisualCompareTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.old = Path(self.tmp.name) / "old.pdf"
        self.new = Path(self.tmp.name) / "new.pdf"

    def test_replaced_scan_page_is_found(self):
        scanned_pdf(self.old, [(100, 300), (100, 300), None])
        scanned_pdf(self.new, [(100, 300), None, None])
        result, _ = compare.compare_pdf(self.old, self.new)
        self.assertEqual(result["visual_compare"], "done")
        self.assertEqual(result["text_affected_new_pages"], [])
        self.assertEqual(result["visual_affected_new_pages"], [2])
        self.assertEqual(result["affected_new_pages"], [2])
        self.assertEqual(result["image_only_new_pages"], [1, 2, 3])

    def test_identical_scans_have_no_changes(self):
        scanned_pdf(self.old, [(100, 300), None])
        scanned_pdf(self.new, [(100, 300), None])
        result, _ = compare.compare_pdf(self.old, self.new)
        self.assertEqual(result["affected_new_pages"], [])

    def test_removed_seal_at_page_bottom_is_found(self):
        from pypdf import PdfWriter
        from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject

        def rect(*values):
            return ArrayObject(FloatObject(value) for value in values)

        for path, sealed in ((self.old, True), (self.new, False)):
            writer = PdfWriter()
            page = writer.add_blank_page(595, 842)
            if sealed:
                look = DecodedStreamObject()
                look.set_data(b"1 0 0 rg 0 0 80 30 re f")
                look.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
                             NameObject("/BBox"): rect(0, 0, 80, 30)})
                stamp = DictionaryObject({
                    NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Stamp"),
                    NameObject("/Rect"): rect(400, 8, 480, 38),  # 完全落在页底 6% 里
                    NameObject("/AP"): DictionaryObject({NameObject("/N"): writer._add_object(look)}),
                })
                page[NameObject("/Annots")] = ArrayObject([writer._add_object(stamp)])
            writer.write(str(path))
        result, _ = compare.compare_pdf(self.old, self.new)
        self.assertEqual(result["visual_compare"], "done")
        self.assertEqual(result["affected_new_pages"], [1])

    def test_render_failure_is_reported_as_limited(self):
        scanned_pdf(self.old, [None])
        scanned_pdf(self.new, [None])
        original = compare.page_images
        compare.page_images = lambda path: (_ for _ in ()).throw(ImportError("no pypdfium2"))
        try:
            result, _ = compare.compare_pdf(self.old, self.new)
        finally:
            compare.page_images = original
        self.assertTrue(result["visual_compare"].startswith("unavailable"))


class CliTest(unittest.TestCase):
    def test_requires_complete_pair(self):
        result = subprocess.run([sys.executable, str(SCRIPT), "--old-docx", "a.docx"], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 2)

    def test_missing_file(self):
        result = subprocess.run([sys.executable, str(SCRIPT), "--old-pdf", "a.pdf", "--new-pdf", "b.pdf"], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 2)
        self.assertIn("文件不存在", result.stdout)


if __name__ == "__main__":
    unittest.main()
