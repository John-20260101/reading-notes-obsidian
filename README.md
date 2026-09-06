# Reading Notes Obsidian 🧠🗂️

> 把一本书拆成结构化读书笔记 / 知识卡片库（Obsidian vault）的 Agent Skill。

对书籍、报告、文章做「检视 → 卡牌化 → 双链 → 跨书联结」，生成可直接用 Obsidian 打开的 Markdown 卡片网络。目标不是"抄书"，而是**拆解、内化、变成可复用可行动的笔记**。

## 功能

- **自动判断书型** — 5 种书型路由：章节经典 / 致用箴言 / 思维模型 / 政策文件 / 小说文学
- **卡片体系** — 总索引 MOC + 主卡 + 子卡三层结构，每卡含原文 / 白话 / 核心 / 现代拆解 / 双链
- **致用落地** — 箴言书用 RIA 便签（R 原文 / I 重述 / A1 经验 / A2 行动）
- **准确性关卡** — 政策/报告数字只来自官方原文，拿不到原文就标 `【待核实：以官方原文为准】`
- **版权边界** — 现代版权书以转述和短摘录为主，不整章复刻原文
- **跨书联结** — 同库多本书之间用 `[[双链]]` 连成思想网络
- **脚本生成** — `lib/build_vault.py` 统一落盘，可重跑、可校验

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

1. 环境变量 `READING_NOTES_OBSIDIAN_OUTPUT_DIR`
2. 用户指定路径
3. 默认路径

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

完整字段设计与真实示例见 `references/book-types.md`。

## 目录结构

```
reading-notes-obsidian/
├── SKILL.md                  # 技能入口（触发与主流程）
├── README.md
├── references/
│   └── book-types.md         # 5 种书型字段设计 + 示例
├── lib/
│   └── build_vault.py        # 可复用 vault 生成库
├── examples/                 # 一次性书稿生成脚本（本地内容产物，默认不提交）
├── evals/
│   └── evals.json            # 评测用例与 rubric
└── .gitignore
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

- 改行为：编辑 `SKILL.md`
- 改书型字段：编辑 `references/book-types.md`
- 改生成逻辑：编辑 `lib/build_vault.py`
- 改评测：编辑 `evals/evals.json`

`lib/build_vault.py` 的 `build_vault()` 支持 `dry_run`、`overwrite`、重复卡名校验，用前读文件顶部 docstring。

## 许可证

MIT
