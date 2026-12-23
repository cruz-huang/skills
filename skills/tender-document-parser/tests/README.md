# tender-document-parser 回归样例

本目录用于保存解析器常见坑的最小样例，避免后续改脚本时出现行为回退。

自动回归（改脚本后必跑）：

```bash
python3 -B tests/test_parser_regressions.py
```

覆盖废标写法与 ★ 条款、评分表分值列与总分门禁、资料清单不编造、固定格式章节定位与整段摘录、DOCX 保真抽取、PDF 表格不重复和 PDF 门禁上限。DOCX 用例需要 `python-docx`，PDF 用例需要 `pdfplumber` 和 `reportlab`，缺库时自动跳过。

手工观察命令：

```bash
python3 scripts/parse_tender.py tests/fixtures/known-pitfalls.md --out-dir <临时目录>
python3 scripts/validate_parse.py --out-dir <临时目录> --source tests/fixtures/known-pitfalls.md
```

说明：`known-pitfalls.md` 是脱敏后的坑点最小样例，不是完整招标文件。它用于观察关键口径是否被正确拆分；由于缺少完整报价/货物清单、评分表和正式固定格式上下文，完整契约校验可能返回 `quality_gate.status=blocked`，这是负例样例的预期现象，不代表真实招标文件解析失败。

重点观察：

- `timeline_matrix.json` 中 1 个月建设周期、5 天交货/安装调试节点、1 个月稳定试运行是否被拆开。
- `fixed_formats.json` 中“格式自拟”是否标为 `self_defined_format`。
- `material_checklist.json` 是否抽出授权书、售后承诺函、业绩合同扫描件、人员证书、产品证明截图等资料项。
