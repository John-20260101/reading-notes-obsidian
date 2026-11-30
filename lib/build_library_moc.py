# -*- coding: utf-8 -*-
"""
生成/刷新「读书笔记」库级总索引（总书库 MOC）。

单本书的 build_vault() 只看得见自己那本书，所以 42 本书会变成 42 座孤岛：
没有库级入口，跨书联结全靠人手写，也看不出哪些概念在多本书里重复。

本脚本扫一遍库，产出 `读书笔记·总书库.md`：

    库统计 → 按书型分组的书表（书名 / 卡数 / 卡片构成 / 总索引双链）
           → 跨书共享概念（≥2 本书出现的同名卡，天然的双链候选）
           → 手工笔记区（重跑时保留）

用法：

    python3 build_library_moc.py <读书笔记库目录>
    python3 build_library_moc.py <读书笔记库目录> --name "读书笔记·总书库" --dry-run

    from build_library_moc import build_library_moc
    build_library_moc("~/Documents/Obsidian Vault/读书笔记")
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from collections import Counter, defaultdict

__all__ = ["build_library_moc", "infer_book_type"]

_SKIP_DIRS = {"node_modules"}
_TYPE_RE = re.compile(r"^类型:\s*(.+)$", re.M)
_INDEX_KEYWORDS = ("总索引", "总览", "MOC", "总书库")

# 卡片类型 → 书型；同型命中越多越可信
_TYPE_TO_BOOKTYPE = {
    "政策/时效文件": ("主要指标卡", "指标卡", "政策转化卡", "政策卡"),
    "小说/文学类": ("人物卡", "诗人卡", "诗作卡", "磨难卡", "卦卡", "法宝卡",
                    "意象卡", "情节卡", "回目卡"),
    "致用/箴言类": ("金句卡", "箴言卡", "名言卡", "RIA便签"),
    "章节体经典": ("章节卡", "本纪卡", "世家卡", "列传卡", "篇卡", "卷卡"),
    "理论/思维模型": ("专题卡", "模型卡", "思维模型卡", "谬误卡", "陷阱卡"),
}
# 同分时的优先级（越靠前越具体）
_TYPE_PRIORITY = ("政策/时效文件", "小说/文学类", "致用/箴言类", "章节体经典", "理论/思维模型")
_BOOKTYPE_ORDER = ("章节体经典", "致用/箴言类", "理论/思维模型", "政策/时效文件",
                   "小说/文学类", "未归类")


def _iter_md(root: str):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if d not in _SKIP_DIRS and not d.startswith(".")]
        for fn in filenames:
            if fn.endswith(".md"):
                yield os.path.join(dirpath, fn)


def infer_book_type(type_counts: Counter) -> str:
    """根据该书里卡片 `类型` 的分布猜书型。"""
    scores = defaultdict(int)
    for t, n in type_counts.items():
        for book_type, tokens in _TYPE_TO_BOOKTYPE.items():
            if any(tok in t for tok in tokens):
                scores[book_type] += n
    if not scores:
        return "未归类"
    best = max(scores.items(), key=lambda kv: (kv[1], -_TYPE_PRIORITY.index(kv[0])
                                               if kv[0] in _TYPE_PRIORITY else 0))
    return best[0]


def _scan(root: str) -> dict:
    """返回 books: {书名: {index, type_counts, card_count, folders}}"""
    books = {}
    stems = defaultdict(set)
    for p in _iter_md(root):
        rel = os.path.relpath(p, root)
        parts = rel.split(os.sep)
        book = parts[0] if len(parts) > 1 else None
        stem = os.path.basename(p)[:-3]
        if book is None:
            continue
        info = books.setdefault(book, {"index": None, "type_counts": Counter(),
                                       "card_count": 0, "folders": Counter()})
        is_root_of_book = len(parts) == 2
        if is_root_of_book and any(k in stem for k in _INDEX_KEYWORDS):
            info["index"] = stem
            continue
        info["card_count"] += 1
        info["folders"][parts[1] if len(parts) > 2 else "（根）"] += 1
        stems[stem].add(book)
        text = open(p, encoding="utf-8", errors="ignore").read(400)
        m = _TYPE_RE.search(text)
        if m:
            info["type_counts"][m.group(1).strip().strip('"').split("（")[0]] += 1
    for book, info in books.items():
        info["book_type"] = infer_book_type(info["type_counts"])
    return {"books": books, "stems": stems}


def build_library_moc(root: str, name: str = "读书笔记·总书库",
                      marker_section: str = "## 📝 手工笔记",
                      dry_run: bool = True) -> str:
    """生成（或刷新）库级 MOC，返回写入的文件路径。"""
    root = os.path.abspath(os.path.expanduser(root))
    data = _scan(root)
    books, stems = data["books"], data["stems"]

    total_cards = sum(b["card_count"] for b in books.values())
    grouped = defaultdict(list)
    for book, info in books.items():
        grouped[info["book_type"]].append((book, info))

    lines = [f"# {name}（MOC）\n",
             f"> 本库共 {len(books)} 本书、{total_cards} 张卡片。"
             f"这是整座笔记库的入口：从一本书的总索引进得去，从共享概念跳得出去。\n"]

    lines.append("## 📚 按书型浏览\n")
    for book_type in _BOOKTYPE_ORDER:
        items = grouped.get(book_type)
        if not items:
            continue
        lines.append(f"### {book_type}（{len(items)} 本）\n")
        lines.append("| 书 | 卡数 | 卡片构成 | 入口 |")
        lines.append("|---|---|---|---|")
        for book, info in sorted(items):
            compose = "、".join(f"{k}×{v}" for k, v in info["folders"].most_common(4))
            entry = f"[[{info['index']}]]" if info["index"] else "_（缺总索引）_"
            lines.append(f"| {book} | {info['card_count']} | {compose} | {entry} |")
        lines.append("")

    shared = {s: sorted(b) for s, b in stems.items() if len(b) > 1}
    lines.append("## 🌏 跨书共享概念（天然的双链候选）\n")
    if shared:
        lines.append("> 同一个卡片名在多本书里出现。这些是最值得做跨书联结的地方——"
                     "也提醒你：同名卡会让双链歧义，做跨书引用时请用 `[[书/卡名]]` 或别名限定。\n")
        for stem, where in sorted(shared.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            lines.append(f"- **{stem}**（{len(where)} 本：{'、'.join(where)}）")
    else:
        lines.append("- （暂无同名概念卡）")
    lines.append("")

    missing = sorted(b for b, i in books.items() if not i["index"])
    if missing:
        lines.append("## ⚠️ 待补齐\n")
        lines.append(f"- 以下书库缺少总索引页：{'、'.join(missing)}")
        lines.append("")

    lines.append(marker_section + "\n")
    lines.append("> 这一节重跑脚本时会被保留，可以写自己的阅读计划、跨书主题、待办。\n")

    body = "\n".join(lines).rstrip() + "\n"
    path = os.path.join(root, f"{name}.md")

    # 保留已有的手工笔记区
    if os.path.exists(path):
        old = open(path, encoding="utf-8").read()
        idx = old.find(marker_section)
        if idx >= 0:
            tail = old[idx:]
            body = body.rstrip() + "\n\n" + tail.strip() + "\n"

    if dry_run:
        print(f"[dry-run] 将写入 {path}（{len(body)} 字符，{len(books)} 本书）")
        return path
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(body)
    print(f"库级 MOC 已生成：{path}")
    print(f"  {len(books)} 本书 / {total_cards} 张卡片 / {len(shared)} 组共享概念")
    if missing:
        print(f"  ⚠️ {len(missing)} 本书缺总索引：{'、'.join(missing[:5])}")
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="build_library_moc",
                                 description="生成读书笔记库级总索引（总书库 MOC）")
    ap.add_argument("root", help="读书笔记库目录")
    ap.add_argument("--name", default="读书笔记·总书库", help="输出文件名（不含 .md）")
    ap.add_argument("--dry-run", action="store_true", help="只打印，不写文件")
    args = ap.parse_args(argv)
    build_library_moc(args.root, name=args.name, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
