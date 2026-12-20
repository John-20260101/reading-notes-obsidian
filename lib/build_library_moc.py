# -*- coding: utf-8 -*-
"""Build a library-level MOC with structured frontmatter and safe merge."""
from __future__ import annotations

import argparse
import os
import sys
from collections import Counter, defaultdict

from build_vault import atomic_write_many
from obsidian_rules import parse_frontmatter, validate_name

__all__ = ["build_library_moc", "infer_book_type"]

_SKIP_DIRS = {"node_modules"}
_INDEX_KEYWORDS = ("总索引", "总览", "MOC", "总书库")
_MANUAL_START = "<!-- reading-notes:manual:start -->"
_MANUAL_END = "<!-- reading-notes:manual:end -->"
_MANUAL_HEADING = "## 📝 手工笔记"
_GLOBAL_DIR = "概念卡"

_TYPE_TO_BOOKTYPE = {
    "政策/时效文件": ("主要指标卡", "指标卡", "政策转化卡", "政策卡"),
    "小说/文学类": (
        "人物卡", "诗人卡", "诗作卡", "磨难卡", "卦卡", "法宝卡",
        "意象卡", "情节卡", "回目卡",
    ),
    "致用/箴言类": ("金句卡", "箴言卡", "名言卡", "RIA便签"),
    "章节体经典": ("章节卡", "本纪卡", "世家卡", "列传卡", "篇卡", "卷卡"),
    "理论/思维模型": ("专题卡", "模型卡", "思维模型卡", "谬误卡", "陷阱卡"),
}
_TYPE_PRIORITY = ("政策/时效文件", "小说/文学类", "致用/箴言类", "章节体经典", "理论/思维模型")
_BOOKTYPE_ORDER = (
    "章节体经典", "致用/箴言类", "理论/思维模型", "政策/时效文件", "小说/文学类", "未归类",
)


def _iter_md(root: str):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            name for name in dirnames
            if name not in _SKIP_DIRS and not name.startswith(".")
        ]
        for filename in filenames:
            if filename.endswith(".md"):
                yield os.path.join(dirpath, filename)


def infer_book_type(type_counts: Counter) -> str:
    scores = defaultdict(int)
    for card_type, count in type_counts.items():
        for book_type, tokens in _TYPE_TO_BOOKTYPE.items():
            if any(token in card_type for token in tokens):
                scores[book_type] += count
    if not scores:
        return "未归类"
    return max(
        scores.items(),
        key=lambda pair: (
            pair[1],
            -_TYPE_PRIORITY.index(pair[0]) if pair[0] in _TYPE_PRIORITY else 0,
        ),
    )[0]


def _scan(root: str) -> dict:
    books = {}
    stems = defaultdict(list)
    for path in _iter_md(root):
        relative = os.path.relpath(path, root)
        parts = relative.split(os.sep)
        if len(parts) < 2:
            continue
        if parts[0] == _GLOBAL_DIR:
            stems[os.path.basename(path)[:-3]].append(relative)
            continue
        book = parts[0]
        stem = os.path.basename(path)[:-3]
        info = books.setdefault(
            book,
            {
                "index": None,
                "type_counts": Counter(),
                "card_count": 0,
                "folders": Counter(),
            },
        )
        if len(parts) == 2 and any(keyword in stem for keyword in _INDEX_KEYWORDS):
            info["index"] = stem
            continue
        info["card_count"] += 1
        info["folders"][parts[1] if len(parts) > 2 else "（根）"] += 1
        stems[stem].append(relative)
        with open(path, encoding="utf-8", errors="ignore") as handle:
            text = handle.read()
        _has, data, error = parse_frontmatter(text)
        if not error and data.get("类型"):
            card_type = str(data["类型"]).strip().split("（", 1)[0]
            info["type_counts"][card_type] += 1
    for info in books.values():
        info["book_type"] = infer_book_type(info["type_counts"])
    return {"books": books, "stems": stems}


def _manual_body(text: str) -> str:
    start = text.find(_MANUAL_START)
    end = text.find(_MANUAL_END, start + len(_MANUAL_START))
    if start >= 0 and end >= 0:
        return text[start + len(_MANUAL_START):end].strip()
    heading = text.find(_MANUAL_HEADING)
    return text[heading:].strip() if heading >= 0 else ""


def build_library_moc(
    root: str,
    name: str = "读书笔记·总书库",
    marker_section: str = _MANUAL_HEADING,
    dry_run: bool = True,
) -> str:
    error = validate_name(name)
    if error:
        raise ValueError(f"库级 MOC 名称无效：{error}")
    root = os.path.abspath(os.path.expanduser(root))
    data = _scan(root)
    books, stems = data["books"], data["stems"]
    total_cards = sum(info["card_count"] for info in books.values())
    grouped = defaultdict(list)
    for book, info in books.items():
        grouped[info["book_type"]].append((book, info))

    lines = [
        "---",
        "类型: 总索引",
        "书: 读书笔记总库",
        "---",
        "",
        f"# {name}（MOC）",
        "",
        f"> 本库共 {len(books)} 本书、{total_cards} 张卡片。",
        "",
        "## 📚 按书型浏览",
        "",
    ]
    for book_type in _BOOKTYPE_ORDER:
        items = grouped.get(book_type)
        if not items:
            continue
        lines.extend(
            (
                f"### {book_type}（{len(items)} 本）",
                "",
                "| 书 | 卡数 | 卡片构成 | 入口 |",
                "|---|---|---|---|",
            )
        )
        for book, info in sorted(items):
            composition = "、".join(
                f"{key}×{value}" for key, value in info["folders"].most_common(4)
            )
            entry = f"[[{info['index']}]]" if info["index"] else "_（缺总索引）_"
            lines.append(f"| {book} | {info['card_count']} | {composition} | {entry} |")
        lines.append("")

    shared = {stem: sorted(paths) for stem, paths in stems.items() if len(paths) > 1}
    lines.extend(("## 🌏 同名笔记待处理", ""))
    if shared:
        lines.extend(
            (
                "> 同名文件会造成双链歧义。不要使用 `[[书/卡名]]`；"
                "请迁移为唯一的书名锚点，或只保留一张真正的全局概念卡。",
                "",
            )
        )
        for stem, paths in sorted(shared.items(), key=lambda pair: (pair[0], pair[1])):
            lines.append(f"- **{stem}**：{'；'.join(paths)}")
    else:
        lines.append("- （暂无同名笔记）")
    lines.append("")

    missing = sorted(book for book, info in books.items() if not info["index"])
    if missing:
        lines.extend(
            (
                "## ⚠️ 待补齐",
                "",
                f"- 以下书缺少总索引页：{'、'.join(missing)}",
                "",
            )
        )
    lines.extend(
        (
            _MANUAL_START,
            marker_section,
            "",
            "> 这一节由生成器保留，可写阅读计划、跨书主题和待办。",
            "",
            _MANUAL_END,
        )
    )
    body = "\n".join(lines).rstrip() + "\n"
    path = os.path.join(root, f"{name}.md")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            old = handle.read()
        manual = _manual_body(old)
        if manual:
            start = body.find(_MANUAL_START) + len(_MANUAL_START)
            end = body.find(_MANUAL_END)
            body = body[:start] + f"\n{manual}\n\n" + body[end:]
    if dry_run:
        print(f"[dry-run] 将写入 {path}（{len(body)} 字符，{len(books)} 本书）")
        return path
    atomic_write_many([(path, body)])
    print(f"库级 MOC 已生成：{path}")
    print(f"  {len(books)} 本书 / {total_cards} 张卡片 / {len(shared)} 组同名笔记")
    if missing:
        print(f"  ⚠️ {len(missing)} 本书缺总索引：{'、'.join(missing[:5])}")
    return path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="build_library_moc",
        description="生成读书笔记库级总索引",
    )
    parser.add_argument("root")
    parser.add_argument("--name", default="读书笔记·总书库")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    build_library_moc(args.root, name=args.name, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
