# Chinese Tender & Bid Skills

**Agent skills that read Chinese tender documents and review bid documents before submission.** They check requirements and problems; they do not write the bid. For Claude Code, Codex and other tools that support agent skills.

[![skills.sh](https://skills.sh/b/cruz-huang/skills)](https://skills.sh/cruz-huang/skills) [简体中文](README.md)

| Skill | Use it when | You get |
|---|---|---|
| [`tender-document-parser`](skills/tender-document-parser/SKILL.md) | A tender document arrives | Disqualification clauses, scoring items, required materials, fixed forms, deadlines and payment milestones, each traceable to the source text |
| [`bid-document-checker`](skills/bid-document-checker/SKILL.md) | A chapter, draft or sealed PDF is ready | Issues ranked P0/P1/P2, each with location, basis, fix and closing condition |

The skills and their output are in Chinese, and the rules follow mainland China tendering practice.

![Bid review report](docs/images/check-report.png)

## Install

Requires Node.js and Python 3.9+.

```bash
npx skills add cruz-huang/skills --skill tender-document-parser --skill bid-document-checker
```

Add `-g` to make them available in every project.

Or, in Claude Code, install both as one plugin:

```text
/plugin marketplace add cruz-huang/skills
/plugin install tender-bid@cruz-huang-skills
```

Either way, install the Python packages:

```bash
python3 -m pip install python-docx pdfplumber pypdf pypdfium2 lxml Pillow
```

Restart your agent, then try the bundled fictional tender:

> Use tender-document-parser on its bundled examples/demo-tender.docx, write the results to the current folder, and list the disqualification clauses, scoring items and required materials.

## For developers

- Structured JSON output with a documented [contract](skills/tender-document-parser/references/parse-contract.md): source hashes, block-level references and quality gates.
- Tender text is treated as untrusted data. Suspected prompt injection is quarantined and blocks downstream use.
- Reports are rendered from Markdown by a deterministic script and checked by a validator.
- Add your organisation's own rules in a `local-rules.md` inside each skill folder (each skill reads only its own copy). The skill reads it first; it overrides the generic defaults but cannot relax disqualification (P0) checks. This repo ignores it; if your own project uses Git, add `local-rules.md` to your `.gitignore` too.

## Limits

- Always verify against the original tender. The skills do not validate digital signatures or certificates, and do not predict scores.
- Checking seals and scanned pages needs a model that can read images.
- Scanned PDFs need OCR first. DOCX gives better results than PDF.
- The scripts run locally, but whatever your agent reads is sent to your model provider.

Issues and pull requests are welcome in Chinese or English. See [CONTRIBUTING](CONTRIBUTING.md). Licensed under [MIT](LICENSE).
