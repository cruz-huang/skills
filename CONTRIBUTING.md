# 参与说明

## 反馈问题

最有用的反馈是一小段**脱敏后的原文**，加上「现在的结果」和「期望的结果」。请去掉单位、姓名、项目编号、价格、电话和印章，不要上传真实的招标或投标文件。

## 改代码

```bash
python3 -m pip install -r tools/requirements-dev.txt
```

```bash
python3 tools/check_public.py
```

```bash
python3 -m unittest discover -s skills/tender-document-parser/tests
```

```bash
python3 -m unittest discover -s skills/bid-document-checker/tests
```

合并请求会自动跑同样的检查。几条约定：

- 修一个误判，就加一条能复现它的测试，用虚构内容。
- 内容要对所有人通用：不写本机路径、单位内部规定、真实项目，不引用仓库外的 Skill。`tools/check_public.py` 会拦住常见的几类。
- 你自己的单位名、客户名可以写进 `.private-terms`，每行一个。这个文件不会提交，检查时会一起查。
- 改了检查项，要同步更新验收卡、报告模板和示例，再用 `render_html_report.py` 重新生成示例网页。
- 改了输出字段，要同步更新 `references/` 里的契约。

## 发版

维护者合并后发版：

1. 改动的 Skill 在 `SKILL.md` 的 `metadata.version` 升版本号：修误判升第三位，加功能升第二位，改输出字段或用法升第一位。
2. `CHANGELOG.md` 按日期写一节，每个 Skill 分开写。
3. 打标签，格式是 `<skill 名>-v<版本号>`，例如 `tender-document-parser-v2.5.0`，再用这一节更新记录发 GitHub Release。

新增 Skill 时，记得把它加进 `.claude-plugin/marketplace.json`，自动检查会提醒。
