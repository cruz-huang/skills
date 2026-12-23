# 招投标 Skills

**让 AI 读懂招标文件，检查投标文件。** 适用于 Claude Code、Codex 等支持 Skill 的 AI 工具。

[![检查](https://github.com/cruz-huang/skills/actions/workflows/check.yml/badge.svg)](https://github.com/cruz-huang/skills/actions/workflows/check.yml)
[![许可 MIT](https://img.shields.io/badge/许可-MIT-blue.svg)](LICENSE)
[English](README.en.md)

招标文件动辄上百页，漏看一条就可能废标。这里有两个 Skill：一个在动笔前把要求拆清楚，一个在递交前逐项核对。

| Skill | 什么时候用 | 你会得到 |
|---|---|---|
| [招标文件解析](skills/tender-document-parser/SKILL.md)<br>`tender-document-parser` | 刚拿到招标文件 | 废标红线、评分项、资料清单、固定格式、工期和付款节点，每条都能查到原文位置 |
| [投标文件检查](skills/bid-document-checker/SKILL.md)<br>`bid-document-checker` | 写完一章、定稿、盖章后 | 按 P0/P1/P2 分级的问题清单，每条写明位置、依据、改法和怎样算改好 |

![投标文件检查报告](docs/images/check-report.png)

## 安装

需要 [Node.js](https://nodejs.org/) 和 Python 3.9 以上。在你的项目文件夹里运行：

```bash
npx skills add cruz-huang/skills --skill tender-document-parser --skill bid-document-checker
```

按提示选择你用的 AI 工具。再装 Python 依赖：

```bash
python3 -m pip install python-docx pdfplumber pypdf pypdfium2 lxml Pillow
```

装好后重启 AI 工具。Windows 上没有 `python3` 时，把命令里的 `python3` 换成 `python`。

## 先用自带示例试一次

解析 Skill 里带了一份虚构的招标文件，不用准备资料。对 AI 说：

> 用 tender-document-parser 解析它自带的示例招标文件 examples/demo-tender.docx，结果放到当前文件夹，告诉我废标红线、评分项和要准备的资料。

会生成一份网页报告和一份 Excel 资料清单：

![招标文件解析报告](docs/images/parse-report.png)

检查报告的完整样子见 [Markdown 示例](skills/bid-document-checker/examples/sample-v3-report.md)。

## 用在自己的项目上

按顺序说这几句就行，文件名换成你的：

1. **拆招标文件**：「解析 `招标文件.docx`，列出废标红线、评分项和资料清单。」
2. **处理疑点**：「把必须人工确认的项逐条列给我，附原文位置。」
3. **查章节或初稿**：「对照招标文件检查 `投标文件-初稿.docx`，先告诉我会废标的问题。」
4. **改完复验**：「我改了报价表和质保条款，只核对两版之间的改动。」
5. **递交前终检**：「检查盖章版 `投标文件.pdf`，重点看签章、日期、页码和报价，出正式报告。」

招标文件同时有 Word 和 PDF 时，用 Word 解析更准。

<details>
<summary>解析会生成哪些文件</summary>

| 文件 | 内容 |
|---|---|
| `parse_report.html` | 给人看的总报告，先打开这个 |
| `material_checklist.xlsx` | 要准备的资料清单 |
| `fixed_formats.md` | 投标函、授权书、偏离表等固定格式摘录 |
| `manual_review_queue.md` | 必须人工确认的疑点 |
| `requirements.json`、`fatal_checklist.json`、`scoring_matrix.json`、`timeline_matrix.json` | 逐条要求、废标红线、评分项、时间与付款节点，供 AI 或你的程序读取 |

字段说明见[解析产物契约](skills/tender-document-parser/references/parse-contract.md)。

</details>

<details>
<summary>检查覆盖哪些内容</summary>

废标与否决项、信息一致性、证据出处、扫描件清晰度、固定格式、签章日期、页码编号、文件属性；投标大纲、报价、商务偏离表、技术偏离表、团队、业绩、资格、授权与售后、技术证明、方案、承诺函、付款交付验收质保。

完整检查项见[验收卡](skills/bid-document-checker/references/acceptance-card.md)。

</details>

## 使用前请知道

- **不能代替人做最后判断。** 递交前请对照招标原文复核。它不判断电子签章是否有效、证书是否真实，也不预测得分。
- **扫描版 PDF 要先做文字识别。** 解析脚本读不出图片里的字，发现大部分页面没有文字时会停下提醒你。旧版 `.doc` 请先另存为 `.docx`。
- **文件会经过你用的 AI 服务。** 自带脚本在你的电脑上运行，但 AI 读取的内容会发给对应的服务商。涉密项目请先确认单位规定。
- **临时预览链接是公开的。** 检查 Skill 有一个可选功能，能生成手机可看的临时网址，知道网址的人都能打开。你不要求，它不会运行。
- **别把真实标书传到公开的地方。** 提问题反馈时也一样，请先去掉单位、姓名、价格、证书和印章。

## 参与改进

遇到解析漏项、误判，欢迎[提交问题](https://github.com/cruz-huang/skills/issues/new/choose)。贴一段脱敏后的原文，再写上你期望的结果，最容易修好。想改代码请看[参与说明](CONTRIBUTING.md)，版本变化见[更新记录](CHANGELOG.md)。

如果它帮你避开了一次废标，点个 Star，让更多做标书的人看到。

## 许可

[MIT](LICENSE)，可以免费使用、修改和商用。
