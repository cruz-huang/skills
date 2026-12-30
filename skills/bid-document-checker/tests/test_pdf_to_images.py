"""PDF 转图要带上电子签章层。"""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pypdfium2 as pdfium
from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject, TextStringObject
from PIL import Image

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "pdf_to_images.py"
sys.path.insert(0, str(SCRIPT.parent))

from pdf_to_images import check_collisions, convert, output_paths, seal_layers


def rect(*values):
    return ArrayObject(FloatObject(v) for v in values)


def make_pdf(path, pages=1, visible=True):
    """第 1 页带一个签章控件；visible 时外观是红色方块。"""
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(200, 200)
    widget = DictionaryObject({
        NameObject("/Type"): NameObject("/Annot"),
        NameObject("/Subtype"): NameObject("/Widget"),
        NameObject("/FT"): NameObject("/Sig"),
        NameObject("/T"): TextStringObject("seal"),
        NameObject("/F"): NumberObject(4),
        NameObject("/Rect"): rect(100, 100, 150, 150) if visible else rect(0, 0, 0, 0),
    })
    if visible:
        stream = DecodedStreamObject()
        stream.set_data(b"1 0 0 rg 0 0 50 50 re f")
        stream.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"), NameObject("/BBox"): rect(0, 0, 50, 50)})
        widget[NameObject("/AP")] = DictionaryObject({NameObject("/N"): writer._add_object(stream)})
    reference = writer._add_object(widget)
    writer.pages[0][NameObject("/Annots")] = ArrayObject([reference])
    writer._root_object[NameObject("/AcroForm")] = DictionaryObject({NameObject("/Fields"): ArrayObject([reference]), NameObject("/SigFlags"): NumberObject(3)})
    writer.write(str(path))


def red_pixels(path):
    with Image.open(path) as image:
        return sum(1 for r, g, b in image.convert("RGB").getdata() if r > 200 and g < 80 and b < 80)


class ConvertTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.pdf = self.root / "社保.pdf"

    def test_seal_layer_is_drawn(self):
        make_pdf(self.pdf)
        result = convert(self.pdf, self.root / "out", dpi=72)
        self.assertEqual(result["seal_pages"], {"1": 1})
        self.assertEqual(result["seal_not_visible"], [])
        self.assertEqual(Path(result["images"][0]).name, "社保.png")
        self.assertGreater(red_pixels(result["images"][0]), 1000)

    def test_plain_render_would_lose_it(self):
        make_pdf(self.pdf)
        target = self.root / "plain.png"
        pdfium.PdfDocument(str(self.pdf))[0].render(scale=1).to_pil().convert("RGB").save(target)
        self.assertEqual(red_pixels(target), 0)

    def test_invisible_signature_is_reported(self):
        make_pdf(self.pdf, visible=False)
        result = convert(self.pdf, self.root / "out", dpi=72)
        self.assertEqual(result["seal_not_visible"], [1])

    def test_page_selection_and_names(self):
        make_pdf(self.pdf, pages=3)
        result = convert(self.pdf, self.root / "out", dpi=72, pages=[2], name="合同")
        self.assertEqual(Path(result["images"][0]).name, "合同_02.png")
        self.assertEqual(result["seal_pages"], {})
        self.assertEqual(seal_layers(self.pdf), {1: 1})

    def test_page_out_of_range(self):
        make_pdf(self.pdf)
        with self.assertRaises(ValueError):
            convert(self.pdf, self.root / "out", pages=[5])

    def test_cli_prompts_for_seal_check(self):
        make_pdf(self.pdf)
        result = subprocess.run([sys.executable, str(SCRIPT), str(self.pdf), "--out-dir", str(self.root / "out"), "--dpi", "72"], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("并排核对", result.stdout)

    def test_same_name_pdfs_are_refused_before_writing(self):
        first, second = self.root / "上一版" / "附件.pdf", self.root / "当前版" / "附件.pdf"
        for path in (first, second):
            path.parent.mkdir()
            make_pdf(path)
        out = self.root / "out"
        result = subprocess.run([sys.executable, str(SCRIPT), str(first), str(second), "--out-dir", str(out)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 2)
        self.assertIn("分开转", result.stdout)
        self.assertFalse(out.exists())

    def test_page_suffix_can_also_collide(self):
        make_pdf(self.root / "附件.pdf", pages=2)
        make_pdf(self.root / "附件_01.pdf")
        plans = [(p, output_paths(p, self.root)) for p in (self.root / "附件.pdf", self.root / "附件_01.pdf")]
        with self.assertRaises(ValueError):
            check_collisions(plans)

    def test_cli_missing_file(self):
        result = subprocess.run([sys.executable, str(SCRIPT), str(self.root / "无.pdf"), "--out-dir", str(self.root)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
