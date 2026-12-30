"""检查工具不能盖掉被检文件。"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import docx

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from output_guard import ensure_safe_outputs  # noqa: E402


class OutputGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bid = self.root / "标书.docx"
        document = docx.Document()
        document.add_paragraph("示例正文")
        document.save(str(self.bid))
        self.before = self.bid.read_bytes()

    def run_script(self, name, *args):
        return subprocess.run([sys.executable, str(SCRIPTS / name), *map(str, args)],
                              capture_output=True, text=True, encoding="utf-8")

    def test_aliases_of_the_input_are_refused(self):
        (self.root / "sub").mkdir()
        aliases = [self.bid, self.root / "sub" / ".." / "标书.docx"]
        for name, link in (("硬链接.json", os.link), ("软链接.json", os.symlink)):
            try:
                link(self.bid, self.root / name)
            except OSError:  # Windows 普通账号可能无权建软链接
                continue
            aliases.append(self.root / name)
        for alias in aliases:
            with self.subTest(alias=alias.name), self.assertRaises(ValueError):
                ensure_safe_outputs([alias], [self.bid])
        ensure_safe_outputs([self.root / "结果.json", None], [self.bid, None])

    def test_two_outputs_must_differ(self):
        with self.assertRaises(ValueError):
            ensure_safe_outputs([self.root / "a.json", self.root / "a.json"], [])

    def test_scripts_leave_the_bid_untouched(self):
        other = self.root / "上一版.docx"
        other.write_bytes(self.before)
        report = self.root / "报告.md"
        report.write_text("## 报告信息\n", encoding="utf-8")
        cases = {
            "inspect_delivery_metadata.py": ["--file", self.bid, "--expected-project", "示例", "--expected-bidder", "示例", "--json-out", self.bid],
            "compare_versions.py": ["--old-docx", other, "--new-docx", self.bid, "--diff-out", self.bid],
            "validate_report.py": ["--md", report, "--document", self.bid, "--stage", "chapter", "--json-out", self.bid],
        }
        for name, args in cases.items():
            with self.subTest(script=name):
                result = self.run_script(name, *args)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn("会盖掉原件", result.stdout + result.stderr)
                self.assertEqual(self.bid.read_bytes(), self.before)

    def test_renderer_refuses_to_replace_its_markdown(self):
        report = self.root / "报告.md"
        report.write_text("原文", encoding="utf-8")
        result = self.run_script("render_html_report.py", "--md", report, "--html", report)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(report.read_text(encoding="utf-8"), "原文")


if __name__ == "__main__":
    unittest.main()
