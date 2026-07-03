# -*- coding: utf-8 -*-
"""
可复用的 Obsidian 读书笔记 vault 生成库。

设计理念：把「拆书 → Obsidian 卡片」中每次都相同的样板（frontmatter、
双链渲染、总索引 MOC、目录创建、统计输出）固化在这里，让每本书的生成脚本
只需准备「内容数据」并调用 build_vault()，而不必重写样板。

用法（在为某本书写的生成脚本里）：

    from build_vault import Card, build_vault

    cards = [
        Card(folder="章节卡", name="第01章",
             frontmatter={"章号": 1, "类型": "章节卡"},
             sections=[("📜 原文", "..."), ("💬 白话", "..."),
                       ("🎯 核心", "..."), ("🔧 现代拆解", "...")],
             links={"关联概念": ["道法自然"]},
             nav=["道德经·总索引", "第02章"],
             tags=["道法自然"]),
        # ... 更多卡片
    ]

    build_vault(
        base_dir="/Users/x/Documents/Obsidian Vault/读书笔记/道德经",
        book_title="道德经",
        index_name="道德经·总索引",
        cards=cards,
        index_intro="《道德经》｜老子 ｜ 81章 + 6概念卡",
        index_sections=[("📖 章节卡", [...]), ...],   # 见 build_index 说明
        cross_links=["与《纳瓦尔宝典》...：[[减少自我]] ↔ [[第08章]]"],
        source_note="原文采用通行王弼本，学术引用请以权威校订本为准。",
    )

一切基于不可变数据：Card 是只读的数据类，函数返回新字符串而不修改入参。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Optional


# ----------------------------- 数据模型 -----------------------------

@dataclass(frozen=True)
class Card:
    """一张卡片的完整描述。frozen=True 保证不可变，避免隐藏副作用。"""
    folder: str                              # 所属子文件夹（如 "章节卡"）；"" 表示放在 vault 根
    name: str                                # 卡片文件名（不含 .md），也是双链锚点
    sections: tuple = ()                     # [(标题, 正文), ...] 有序小节
    frontmatter: Optional[dict] = None       # YAML frontmatter 键值
    links: Optional[dict] = None             # {"关联概念": ["A", "B"]} → 渲染为双链小节
    nav: tuple = ()                          # 顶部导航双链锚点列表，如 ["总索引", "第02章"]
    tags: tuple = ()                         # 底部 #标签（不含 #）

    def __post_init__(self):
        # 允许调用方传 list，内部转 tuple 以维持不可变
        object.__setattr__(self, "sections", tuple(self.sections))
        object.__setattr__(self, "nav", tuple(self.nav))
        object.__setattr__(self, "tags", tuple(self.tags))


# ----------------------------- 渲染辅助 -----------------------------

def render_links(names) -> str:
    """把名称列表渲染为顿号分隔的 Obsidian 双链；空列表返回 （无）。"""
    names = [n for n in (names or []) if n]
    return "、".join(f"[[{n}]]" for n in names) if names else "（无）"


def _render_frontmatter(fm: Optional[dict]) -> str:
    if not fm:
        return ""
    lines = ["---"]
    for k, v in fm.items():
        if isinstance(v, (list, tuple)):
            v = "[" + ", ".join(str(x) for x in v) + "]"
        lines.append(f"{k}: {v}")
    lines.append("---\n")
    return "\n".join(lines)


def render_card(card: Card, index_name: str) -> str:
    """把一张 Card 渲染成完整 markdown 文本（纯函数，不落盘）。"""
    parts = []
    fm = _render_frontmatter(card.frontmatter)
    if fm:
        parts.append(fm)

    parts.append(f"# {card.name}\n")

    # 顶部导航：总是先回总索引，再接调用方给的其它锚点
    nav_anchors = []
    if index_name and index_name not in card.nav:
        nav_anchors.append(index_name)
    nav_anchors.extend(card.nav)
    if nav_anchors:
        parts.append("> " + " ｜ ".join(f"[[{a}]]" for a in nav_anchors) + "\n")

    for title, body in card.sections:
        parts.append(f"## {title}\n{body}\n")

    if card.links:
        for label, names in card.links.items():
            parts.append(f"## 🔗 {label}\n{render_links(names)}\n")

    if card.tags:
        parts.append(" ".join(f"#{t}" for t in card.tags))

    return "\n".join(parts).rstrip() + "\n"


def build_index(index_name: str, intro: str, sections, cross_links=None,
                source_note=None) -> str:
    """
    生成总索引 MOC 文本。

    sections: [(小节标题, 内容行列表), ...]，内容行是已经写好的 markdown 字符串
              （例如 "- [[第01章]] — 道可道非常道" 或一行表格）。
    cross_links: 跨书联结行列表（每行一个 markdown 字符串）。
    source_note: 版本/来源提醒，会放在开头 ⚠️ 处。
    """
    lines = [f"# {index_name}（MOC）\n", f"> {intro}\n"]
    if source_note:
        lines.append(f"> ⚠️ {source_note}\n")

    for title, rows in sections:
        lines.append(f"## {title}\n")
        lines.extend(rows)
        lines.append("")

    if cross_links:
        lines.append("## 🌏 跨书联结\n")
        lines.extend(cross_links)
        lines.append("")
        lines.append("> 提示：多本书同处一个 Obsidian 库时，跨书 `[[双链]]` 可直接跳转，"
                     "关系图谱会显示书与书之间的思想连接。")

    return "\n".join(lines).rstrip() + "\n"


# ----------------------------- 落盘入口 -----------------------------

def build_vault(base_dir, book_title, index_name, cards,
                index_intro, index_sections,
                cross_links=None, source_note=None, index_body=None):
    """
    生成整个 vault：创建目录、写每张卡片、写总索引，最后打印统计。

    index_body: 可选，若提供则直接作为总索引正文（跳过 build_index），
                用于调用方想完全自定义索引的情况。
    """
    os.makedirs(base_dir, exist_ok=True)

    # 按需创建子文件夹
    folders = {c.folder for c in cards if c.folder}
    for f in sorted(folders):
        os.makedirs(os.path.join(base_dir, f), exist_ok=True)

    # 写卡片
    counts = {}
    for card in cards:
        text = render_card(card, index_name)
        target_dir = os.path.join(base_dir, card.folder) if card.folder else base_dir
        path = os.path.join(target_dir, f"{card.name}.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        counts[card.folder or "（根目录）"] = counts.get(card.folder or "（根目录）", 0) + 1

    # 写总索引
    if index_body is None:
        index_body = build_index(index_name, index_intro, index_sections,
                                 cross_links, source_note)
    with open(os.path.join(base_dir, f"{index_name}.md"), "w", encoding="utf-8") as fh:
        fh.write(index_body)

    # 统计
    print(f"《{book_title}》vault 已生成：{base_dir}")
    for folder, n in sorted(counts.items()):
        print(f"  {folder}: {n} 张卡片")
    print(f"  总索引: {index_name}.md")
    total = sum(counts.values()) + 1
    print(f"  合计 {total} 个文件")
    return base_dir
