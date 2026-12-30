# 招投标 Skills

**让 AI 拆解招标文件，检查投标文件。** 适用于招标、采购、磋商、询价文件，支持 Word 和文字版 PDF。它只查要求和问题，不替你写标书，默认也不改你的文件。

在 Claude Code、Codex 等支持 Skill 的 AI 工具里使用。

[![自动测试](https://github.com/cruz-huang/skills/actions/workflows/check.yml/badge.svg)](https://github.com/cruz-huang/skills/actions/workflows/check.yml)
[![许可 MIT](https://img.shields.io/badge/许可-MIT-blue.svg)](LICENSE)
[![skills.sh](https://skills.sh/b/cruz-huang/skills)](https://skills.sh/cruz-huang/skills)
[English](README.en.md)

招标文件动辄上百页，漏看一条就可能废标。这里有两个 Skill：一个在动笔前把要求拆清楚，一个在递交前逐项核对。

| Skill | 什么时候用 | 你会得到 |
|---|---|---|
| [招标文件解析](skills/tender-document-parser/SKILL.md)<br>`tender-document-parser` | 刚拿到招标文件 | 废标红线、评分项、资料清单、固定格式、工期和付款节点，附原文位置；拿不准的单独列出来请你确认 |
| [投标文件检查](skills/bid-document-checker/SKILL.md)<br>`bid-document-checker` | 写完一章、初稿、定稿、盖章后 | 按轻重分级的问题清单（P0 废标、P1 重大风险、P2 一般优化），每条写明位置、依据、改法和怎样算改好 |

![投标文件检查报告](docs/images/check-report.png)

*投标文件检查报告样例，内容为虚构。*

## 安装

先装好 [Node.js](https://nodejs.org/) 和 [Python](https://www.python.org/downloads/) 3.9 以上。打开终端（Windows 用 PowerShell），进入你的标书文件夹，运行：

```bash
npx skills add cruz-huang/skills --skill tender-document-parser --skill bid-document-checker
```

按提示选择你用的 AI 工具。命令末尾加 `-g`，以后所有项目都能用；只想装一个，就删掉另一个 `--skill`。

再装读写 Word 和 PDF 用的 Python 工具包。Windows 提示找不到 `python3` 时，换成 `python`：

```bash
python3 -m pip install python-docx pdfplumber pypdf pypdfium2 lxml Pillow
```

装好后**重启 AI 工具**。

<details>
<summary>用 Claude Code 插件装</summary>

在 Claude Code 里输入：

```text
/plugin marketplace add cruz-huang/skills
/plugin install tender-bid@cruz-huang-skills
```

两个 Skill 一起装上。上面的 Python 工具包仍然要装。

</details>

## 先用自带示例试一次

解析 Skill 自带一份虚构的招标文件，不用准备资料。跑通这一步，就说明装好了。对 AI 说：

> 用 tender-document-parser 解析它自带的示例招标文件 examples/demo-tender.docx，结果放到当前文件夹的「示例解析」里，告诉我废标红线、评分项和要准备的资料。

跑完后打开「示例解析」里的网页报告 `parse_report.html` 和资料清单 `material_checklist.xlsx`：

![招标文件解析报告](docs/images/parse-report.png)

检查 Skill 没有附带示例标书，可以先看一份[完整的检查报告](skills/bid-document-checker/examples/sample-v3-report.md)，再拿自己写好的一章试。

## 用在自己的项目上

把招标文件和投标文件放进同一个文件夹，按顺序对 AI 说。文件名换成你的：

1. **拆招标文件**：「解析 `招标文件.docx`，列出废标红线、评分项和资料清单。」
2. **处理疑点**：「把必须人工确认的项逐条列给我，附原文位置。」
3. **查章节或初稿**：「对照招标文件检查 `投标文件-初稿.docx`，先告诉我会废标的问题。」
4. **改完复验**：「`投标文件-v2.docx` 是在 `投标文件-v1.docx` 上改的，改了报价表和质保条款，只核对两版之间的改动。」上一版要先出过正式报告。
5. **递交前终检**：「检查盖章版 `投标文件.pdf`，重点看签章、日期、页码和报价，出正式报告。」

招标文件同时有 Word 和 PDF 时，用 Word 解析更准。

### 加上本单位的规定

每个单位对页码、资质口径、报价格式可能有自己的要求。在装好的 Skill 文件夹里（例如 `.claude/skills/bid-document-checker/`）新建一个 `local-rules.md`，用大白话写上，例如「页码从目录后第一页开始编」。每个 Skill 只读自己文件夹里的这份，两个都用就各放一份（内容可以相同）。开工前会先读它，和通用做法冲突时按它来；但它不能放宽废标判定。本仓库已忽略这个文件；如果你的项目用 Git 管理，请自己把 `local-rules.md` 加进项目的 `.gitignore`，免得单位规定被一起提交。更新 Skill 前先把它复制出来备份。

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
- **扫描版 PDF 要先做文字识别（OCR）。** 解析脚本读不出图片里的字，发现大部分页面没有文字时会停下提醒你。旧版 `.doc` 请先另存为 `.docx`。
- **查签章和扫描件，要用能看图的模型。** 模型看不了图时，这几项会标成「受限」，需要你自己核对。
- **文件会经过你用的 AI 服务。** 自带脚本在你的电脑上运行，但 AI 读取的内容会发给对应的服务商。涉密项目请先确认单位规定。
- **临时预览链接是公开的。** 检查 Skill 有一个可选功能，能生成手机可看的临时网址（需另装 `cloudflared`），知道网址的人都能打开。你不要求，它不会运行。
- **别把真实标书传到公开的地方。** 提问题反馈时也一样，请先去掉单位、姓名、价格、证书和印章。

## 参与改进

遇到漏项、误判、报错，或者有想要的功能，欢迎[提交问题](https://github.com/cruz-huang/skills/issues/new/choose)。贴一段去掉敏感信息的原文，再写上你期望的结果，最容易修好。想改代码请看[参与说明](CONTRIBUTING.md)，版本变化见[更新记录](CHANGELOG.md)。

<details>
<summary>给开发者：可以复用的部分</summary>

- [解析产物契约](skills/tender-document-parser/references/parse-contract.md)：JSON 字段、原文引用、文件指纹和质量门，可以直接接到你的程序。
- [验收卡](skills/bid-document-checker/references/acceptance-card.md)和[报告契约](skills/bid-document-checker/references/report-contract.md)：检查项编号、分级规则和报告校验。
- 招标文件里的文字一律当作数据，疑似指挥 AI 的内容会被隔离，并拦住后续使用。
- 脚本可以脱离 AI 单独运行，例如在本仓库根目录执行 `python3 skills/tender-document-parser/scripts/parse_tender.py 招标文件.docx`。

</details>

如果它帮你避开了一次废标，点个 Star，让更多做标书的人看到。

## 许可

[MIT](LICENSE)，可以免费使用、修改和商用。
