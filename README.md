# Reading Notes Obsidian 🧠🗂️

> 把一本书拆成结构化读书笔记 / 知识卡片库（Obsidian vault）的 Agent Skill。
>
> 当前版本：`v1.0.0`

对书籍、报告、文章做「检视 → 卡牌化 → 双链 → 跨书联结」，生成可直接用 Obsidian 打开的 Markdown 卡片网络。目标不是"抄书"，而是**拆解、内化、变成可复用可行动的笔记**。

## 功能

- **自动判断书型** — 5 种书型路由：章节经典 / 致用箴言 / 思维模型 / 政策文件 / 小说文学
- **卡片体系** — 总索引 MOC + 主卡 + 子卡三层结构，每卡含原文 / 白话 / 核心 / 现代拆解 / 双链
- **致用落地** — 箴言书用 RIA 便签（R 原文 / I 重述 / A1 经验 / A2 行动）
- **准确性关卡** — 政策/报告数字只来自官方原文，拿不到原文就标 `【待核实：以官方原文为准】`
- **版权边界** — 现代版权书以转述和短摘录为主，不整章复刻原文
- **脚本生成** — `lib/build_vault.py` 统一落盘，可重跑、可校验
- **默认保护已有笔记** — 卡片默认不覆盖；总索引合并生成区、手工区和旧跨书联结；写入失败可回滚
- **全库唯一锚点** — 书内卡片自动加 `<书名>·`，跨书概念落到唯一 `概念卡/`，不再靠同名文件加别名
- **生成后自检** — 同一 Markdown 解析器查断链、代码块误报、表格别名、路径式链接、同名文件和 schema
- **库级总索引** — `lib/build_library_moc.py` 把 40+ 本书按书型组织成一张总书库 MOC

## 使用方法

直接说明想拆的书即可触发，无需记忆命令：

```
帮我把《孙子兵法》做成 Obsidian 读书笔记
给《原则》这本书生成读书笔记卡片
我想拆解《2025中国人工智能产业发展报告》，先搭框架
把《西游记》做成人物卡和章节卡
```

也可以给 PDF / EPUB / TXT / 网页，或只给书名。

### 输出位置

默认 `~/Documents/Obsidian Vault/读书笔记/<书名>/`，目录不存在会自动创建。优先级：

1. 用户明确指定的路径
2. 环境变量 `READING_NOTES_OBSIDIAN_OUTPUT_DIR` 指定的库根，脚本自动追加 `<书名>`
3. 默认库根 `~/Documents/Obsidian Vault/读书笔记/`

生成脚本统一调用 `resolve_output_dir(book_title, requested=...)`。

### 输出语言

默认中文，也可按用户要求生成英文笔记。

## 分析框架

| 书型 | 卡片体系 |
|------|---------|
| 章节体经典 | 总索引 + 章节卡 + 概念卡 |
| 致用/箴言类 | 总索引 + 主题卡 + 概念卡 + 金句卡（RIA） |
| 理论/思维模型 | 总索引 + 主题卡 + 概念卡 + 专题卡 |
| 政策/时效文件 | 总索引 + 篇章卡 + 指标卡 + 政策转化卡 |
| 小说/文学类 | 总索引 + 篇章卡 + 人物卡 + 概念卡 |

完整字段设计与真实示例见 `references/book-types.md`；frontmatter 键名统一表见 `references/frontmatter-schema.md`。

## 目录结构

```
reading-notes-obsidian/
├── SKILL.md                        # 技能入口（触发与主流程）
├── README.md
├── references/
│   ├── book-types.md               # 5 种书型字段设计 + 示例
│   └── frontmatter-schema.md       # frontmatter 键统一表
├── lib/
│   ├── build_vault.py              # 可复用 vault 生成库
│   ├── obsidian_rules.py           # 生成器与体检器共用的命名、链接、schema 规则
│   ├── link_audit.py               # 库级链接体检（默认只读）
│   └── build_library_moc.py        # 库级总索引生成
├── examples/                       # 一次性书稿生成脚本（默认不提交）
├── evals/
│   ├── evals.json                  # LLM-as-judge 用例与 rubric
│   └── run_smoke.py                # 确定性回归测试
└── .github/workflows/skill-tests.yml
```

## 安装

把本目录放到 Agent Skills 目录即可，例如：

```bash
# Codex / 通用 skills 目录
git clone https://github.com/John-20260101/reading-notes-obsidian.git ~/.agents/skills/reading-notes-obsidian

# Claude Code 目录
git clone https://github.com/John-20260101/reading-notes-obsidian.git ~/.claude/skills/reading-notes-obsidian
```

安装后依据 `SKILL.md` 的 `description` 自动触发，无需额外配置 slash command。

## 开发

```bash
# 确定性回归测试（无强制第三方依赖；CI 另装 PyYAML 跑完整 YAML 校验）
python3 evals/run_smoke.py -v

# 库级体检
python3 lib/link_audit.py ~/Documents/Obsidian\ Vault/读书笔记
python3 lib/link_audit.py ~/Documents/Obsidian\ Vault/读书笔记 --json
python3 lib/link_audit.py ~/Documents/Obsidian\ Vault/读书笔记 --migration-plan

# 刷新库级总索引
python3 lib/build_library_moc.py ~/Documents/Obsidian\ Vault/读书笔记 --dry-run
```

- 改行为：编辑 `SKILL.md`
- 改书型字段：编辑 `references/book-types.md`
- 改生成逻辑：编辑 `lib/build_vault.py`
- 改评测：编辑 `evals/evals.json` 与 `evals/run_smoke.py`

`build_vault()` 关键参数：`library_dir`（跨书校验与全局概念根）、`known_titles`、
`strict`、`index_mode="merge"`（默认）、`overwrite=False`（默认）、`dry_run`。
书内 `Card` 默认 `scope="book"`；共享永久概念用 `scope="global"`。返回 `BuildReport`
（str 子类，值等于 base_dir），额外报告链接、重名、schema 和旧锚点迁移。
完整说明见 `lib/build_vault.py` 顶部 docstring。

## 许可证

MIT
