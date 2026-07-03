# Reading Notes Obsidian — Claude CodeObsidian — Claude Code Skill

Generate structured reading notes as ready-to-use Obsidian vaults — directly from Claude Code.

## Overview

This Claude Code slash-command skill turns books, reports, and articles into a fully-linked Obsidian vault. It auto-detects the book/ material type and applies the appropriate note-taking template:

| Book Type | For | Structure |
|---|---|---|
| **Chapter-based classics** | 《The Art of War》, textbooks | Index + per-chapter cards + concept cards. Each card: original text, plain-language explanation, core idea, modern-day take, wikilinks. |
| **Actionable / principles books** | 《Principles》, how-to guides | Index + theme cards + concept cards + quote cards (RIA format: R=reading, I=interpretation, A1/A2=application). |
| **Policy / time-sensitive reports** | Industry reports, whitepapers | Chapter cards + indicator cards + transformation cards. **Accuracy guardrails** — never fabricates data, marks all data slots as `【待核实：以官方原文为准】`. |

## Features

- **Auto-type detection** — identifies whether the input is a classic, a principles book, or a time-sensitive report, then chooses the right template
- **Obsidian-native output** — Markdown files with wikilinks (`[[...]]`), tags, and frontmatter. Open the generated folder as an Obsidian vault and you're done.
- **Script-based generation** — a Python script (`scripts/build_vault.py`) generates all cards from a structured JSON manifest, ensuring consistency
- **Accuracy guardrails** — for reports/ policy docs, refuses to invent numbers and prompts the user for verified data
- **Bilingual** — supports both Chinese and English content

## Installation

1. Install the skill via Claude Code's skill management:

   ```bash
   # From within Claude Code:
   /install reading-notes-obsidian
   ```

2. Done. The skill is now available as a slash command.

## Usage

In Claude Code, invoke:

```
/reading-notes-obsidian 帮我把《孙子兵法》做成 Obsidian 读书笔记
/reading-notes-obsidian 给《原则》这本书生成读书笔记卡片
/reading-notes-obsidian 我想拆解《2025中国人工智能产业发展报告》
```

The skill will:

1. **Analyze** the input to determine the book type (classic / actionable / report)
2. **Scaffold** the vault structure: index, card templates, and link schema
3. **Generate** all cards using `build_vault.py` (for output outside context window)
4. **Deliver** a ready-to-open Obsidian vault folder

### Output Location

By default, vaults are written to the working directory. You can configure a default path in the skill settings.

## Files

```
reading-notes-obsidian/
├── SKILL.md                  # Skill definition (entry point)
├── references/
│   └── book-types.md         # Book classification taxonomy
├── scripts/
│   └── build_vault.py        # Vault generation script
└── evals/
    └── evals.json            # Evaluation cases
```

## How It Works

1. **SKILL.md** — the slash-command entry point. When invoked, Claude Code reads this file and follows its instructions.
2. **book-types.md** — the classification reference. Defines the three book types (classic, actionable, report) with per-type templates, link patterns, and accuracy policies.
3. **build_vault.py** — a Python script that reads a structured JSON manifest and writes all Markdown card files into the target directory. Used when the vault is too large to fit in a single Claude response.
4. **evals.json** — quality assurance scenarios used to test the skill's behavior.

## Development

To modify the skill:

1. Edit `SKILL.md` for behavior changes
2. Edit `references/book-types.md` for taxonomy changes
3. Edit `scripts/build_vault.py` for generation logic changes

To run evaluations:

```bash
# Trigger evaluations from within Claude Code
# (evaluation prompts and expected outputs are in evals/evals.json)
```

## Related

- [Claude Code Skills](https://docs.anthropic.com/en/docs/claude-code/skills)
- [Obsidian](https://obsidian.md)