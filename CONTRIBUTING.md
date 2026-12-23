# 参与说明

## 反馈问题

最有用的反馈是一小段**脱敏后的原文**，加上「现在的结果」和「期望的结果」。请去掉单位、姓名、项目编号、价格、电话和印章，不要上传真实的招标或投标文件。

## 改代码

```bash
python3 -m pip install -r skills/tender-document-parser/requirements.txt -r skills/bid-document-checker/requirements.txt reportlab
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
