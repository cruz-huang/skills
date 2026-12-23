#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for read-only DOCX/PDF metadata inspection."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path


SKILL_ROOT = Path(__file__).resolve().parents[1]
INSPECTOR = SKILL_ROOT / "scripts" / "inspect_delivery_metadata.py"
PROJECT = "示例算力采购项目"
BIDDER = "示例投标人有限公司"


def core_xml(**values: str) -> str:
    mapping = {
        "title": "dc:title",
        "subject": "dc:subject",
        "creator": "dc:creator",
        "lastModifiedBy": "cp:lastModifiedBy",
        "revision": "cp:revision",
    }
    body = "".join(f"<{mapping[key]}>{value}</{mapping[key]}>" for key, value in values.items())
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"{body}</cp:coreProperties>"
    )


def app_xml(company: str = BIDDER) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
        "<Template>Normal.dotm</Template><TotalTime>37</TotalTime>"
        f"<Application>Microsoft Word</Application><Company>{company}</Company></Properties>"
    )


W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def document_xml(body: str) -> str:
    return f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{W_NS}"><w:body>{body}</w:body></w:document>'


def write_docx(
    path: Path,
    *,
    core: dict[str, str] | None = None,
    company: str = BIDDER,
    custom: str | None = None,
    comments: bool = False,
    tracked: bool = False,
    template: str | None = None,
    body: str = "<w:p><w:r><w:t>正文</w:t></w:r></w:p>",
    footer: str | None = None,
) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("docProps/core.xml", core_xml(**(core or {"title": PROJECT, "creator": BIDDER, "revision": "1"})))
        archive.writestr("docProps/app.xml", app_xml(company))
        if custom is not None:
            archive.writestr(
                "docProps/custom.xml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" '
                'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
                f'<property name="History"><vt:lpwstr>{custom}</vt:lpwstr></property></Properties>',
            )
        settings = '<w:settings xmlns:w="urn:w" xmlns:r="urn:r">'
        if tracked:
            settings += "<w:trackRevisions/>"
        if template:
            settings += '<w:attachedTemplate r:id="rId1"/>'
        settings += "</w:settings>"
        archive.writestr("word/settings.xml", settings)
        if template:
            archive.writestr(
                "word/_rels/settings.xml.rels",
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rId1" Target="{template}"/></Relationships>',
            )
        archive.writestr("word/document.xml", document_xml(body))
        if footer is not None:
            archive.writestr("word/footer1.xml", f'<w:ftr xmlns:w="{W_NS}">{footer}</w:ftr>')
        if comments:
            archive.writestr(
                "word/comments.xml",
                f'<w:comments xmlns:w="{W_NS}"><w:comment w:id="0" w:author="张三"><w:p><w:r><w:t>改这里</w:t></w:r></w:p></w:comment></w:comments>',
            )


def inspect(path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(INSPECTOR),
            "--file",
            str(path),
            "--expected-project",
            PROJECT,
            "--expected-bidder",
            BIDDER,
        ],
        capture_output=True,
        text=True, encoding="utf-8",
    )


class InspectDeliveryMetadataTests(unittest.TestCase):
    def test_clean_docx_passes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "clean.docx"
            write_docx(path)
            result = inspect(path)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            payload = json.loads(result.stdout)
            self.assertEqual(payload["status"], "clean")
            self.assertEqual(payload["counts"]["P0"], 0)
            self.assertEqual(payload["counts"]["P1"], 0)

    def test_docx_personal_version_template_custom_comments_and_revision_are_p1(self) -> None:
        variants = {
            "author": {"core": {"title": PROJECT, "creator": "张三", "revision": "1"}},
            "last-saver": {"core": {"title": PROJECT, "creator": BIDDER, "lastModifiedBy": "李四", "revision": "1"}},
            "template": {"template": "/Users/zhangsan/Templates/bid.dotx"},
            "custom": {"custom": "内部版本 7"},
            "comments": {"comments": True},
            "tracked": {"tracked": True},
            "inserted": {"body": '<w:p><w:ins w:id="1" w:author="张三"><w:r><w:t>新增承诺</w:t></w:r></w:ins></w:p>'},
            "deleted-in-footer": {"footer": '<w:p><w:del w:id="2" w:author="李四"><w:r><w:delText>旧</w:delText></w:r></w:del></w:p>'},
            "format-change": {"body": '<w:p><w:r><w:rPr><w:b/><w:rPrChange w:id="3" w:author="王五"><w:rPr/></w:rPrChange></w:rPr><w:t>加粗</w:t></w:r></w:p>'},
            "hidden": {"body": '<w:p><w:r><w:rPr><w:vanish/></w:rPr><w:t>内部备注</w:t></w:r></w:p>'},
        }
        with tempfile.TemporaryDirectory() as directory:
            for name, options in variants.items():
                with self.subTest(name=name):
                    path = Path(directory) / f"{name}.docx"
                    write_docx(path, **options)
                    result = inspect(path)
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    payload = json.loads(result.stdout)
                    self.assertGreater(payload["counts"]["P1"], 0)
            self.assertNotIn("张三", inspect(Path(directory) / "author.docx").stdout)

    def test_word_defaults_are_not_findings(self) -> None:
        """Normal.dotm、保存次数、编辑时长、空批注文件和隐藏的段落标记都不是痕迹。"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "word-defaults.docx"
            body = '<w:p><w:pPr><w:rPr><w:vanish/></w:rPr></w:pPr><w:r><w:t>正文</w:t></w:r></w:p>'
            write_docx(path, core={"title": PROJECT, "creator": BIDDER, "revision": "23"}, body=body)
            with zipfile.ZipFile(path, "a") as archive:
                archive.writestr("word/comments.xml", f'<w:comments xmlns:w="{W_NS}"/>')
            result = inspect(path)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertEqual(json.loads(result.stdout)["counts"]["P1"], 0)

    def test_project_number_or_name_both_count(self) -> None:
        """标题写项目名称、只传项目编号会误判；两个都传，命中任一即可。"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "by-name.docx"
            write_docx(path, core={"title": f"{PROJECT}投标文件", "creator": BIDDER})
            command = [sys.executable, str(INSPECTOR), "--file", str(path), "--expected-bidder", BIDDER]
            only_number = subprocess.run(command + ["--expected-project", "DEMO-2026-001"], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(only_number.returncode, 1)
            both = subprocess.run(command + ["--expected-project", "DEMO-2026-001", "--expected-project", PROJECT],
                                  capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(both.returncode, 0, both.stdout)

    def test_hidden_text_with_other_project_is_p0(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "hidden-project.docx"
            write_docx(path, body='<w:p><w:r><w:rPr><w:vanish/></w:rPr><w:t>历史会议室采购项目</w:t></w:r></w:p>')
            result = inspect(path)
            self.assertEqual(result.returncode, 1)
            self.assertGreater(json.loads(result.stdout)["counts"]["P0"], 0)
            self.assertNotIn("历史会议室", result.stdout)

    def test_other_bidder_and_other_project_are_p0(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            bidder_path = Path(directory) / "other-bidder.docx"
            write_docx(bidder_path, company="竞争公司有限公司")
            project_path = Path(directory) / "other-project.docx"
            write_docx(project_path, core={"title": "历史会议室采购项目投标文件", "creator": BIDDER, "revision": "1"})
            for path in (bidder_path, project_path):
                with self.subTest(path=path.name):
                    result = inspect(path)
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    self.assertGreater(json.loads(result.stdout)["counts"]["P0"], 0)
            self.assertNotIn("竞争公司有限公司", inspect(bidder_path).stdout)

    def test_clean_and_risky_pdf(self) -> None:
        try:
            from pypdf import PdfWriter
        except ImportError:
            self.skipTest("pypdf unavailable")
        with tempfile.TemporaryDirectory() as directory:
            clean = Path(directory) / "clean.pdf"
            writer = PdfWriter()
            writer.add_blank_page(width=72, height=72)
            writer.add_metadata({"/Title": PROJECT, "/Author": BIDDER, "/Creator": "Microsoft Word"})
            with clean.open("wb") as target:
                writer.write(target)
            self.assertEqual(inspect(clean).returncode, 0)

            risky = Path(directory) / "risky.pdf"
            writer = PdfWriter()
            writer.add_blank_page(width=72, height=72)
            writer.add_metadata({"/Title": "历史会议室采购项目投标文件", "/Author": "王五"})
            with risky.open("wb") as target:
                writer.write(target)
            result = inspect(risky)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            payload = json.loads(result.stdout)
            self.assertGreater(payload["counts"]["P0"], 0)
            self.assertGreater(payload["counts"]["P1"], 0)
            self.assertNotIn("王五", result.stdout)

    def test_pdf_xmp_author_is_checked(self) -> None:
        try:
            from pypdf import PdfWriter
            from pypdf.generic import NameObject, StreamObject
        except ImportError:
            self.skipTest("pypdf unavailable")
        xmp = (
            '<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?><x:xmpmeta xmlns:x="adobe:ns:meta/">'
            '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            '<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/">'
            '<dc:creator><rdf:Seq><rdf:li>赵六</rdf:li></rdf:Seq></dc:creator>'
            '</rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="w"?>'
        ).encode("utf-8")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "xmp.pdf"
            writer = PdfWriter()
            writer.add_blank_page(width=72, height=72)
            writer.add_metadata({"/Title": PROJECT, "/Author": BIDDER})
            stream = StreamObject()
            stream.set_data(xmp)
            stream[NameObject("/Type")] = NameObject("/Metadata")
            stream[NameObject("/Subtype")] = NameObject("/XML")
            writer._root_object[NameObject("/Metadata")] = writer._add_object(stream)
            with path.open("wb") as target:
                writer.write(target)
            result = inspect(path)
            self.assertEqual(result.returncode, 1, result.stdout)
            fields = {item["field"] for item in json.loads(result.stdout)["findings"]}
            self.assertIn("xmp.author", fields)
            self.assertNotIn("赵六", result.stdout)

    def test_unsupported_file_returns_limited(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "delivery.txt"
            path.write_text("x", encoding="utf-8")
            result = inspect(path)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stdout)["status"], "limited")


if __name__ == "__main__":
    unittest.main()
