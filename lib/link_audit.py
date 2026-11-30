# -*- coding: utf-8 -*-
"""
读书笔记库的「链接体检」工具（默认只读）。

解决的问题：一本书一个 vault 子目录时，生成脚本只看得到自己这本书，
于是跨书的 `[[双链]]`、同名卡片、说明性文字里的 `[[双链]]` 二字，都会在
Obsidian 里变成断链或幻影节点，而单本生成时完全察觉不到。

用法：

    from link_audit import audit_library
    report = audit_library("~/Documents/Obsidian Vault/读书笔记")

命令行：

    python3 link_audit.py <读书笔记库目录>                 # 人读报告
    python3 link_audit.py <读书笔记库目录> --json          # 机读（Agent 用）
    python3 link_audit.py <读书笔记库目录> --book 史记      # 只查一本书
    python3 link_audit.py <读书笔记库目录> --fix-backticks  # 显式改写：给幻影双链加反引号

检查项：
    dangling          链接目标在库内不存在（考虑「文件名」与「库内相对路径」两种解析）
    phantom           说明性散文里的裸 `[[双链]]` 之类，指向真实文件却污染关系图谱
    duplicate_names   同一笔记名出现在多本书里 → 双链歧义、图谱合并
    missing_index     书库子目录里没有总索引页
    bad_frontmatter   YAML 解析失败
    no_frontmatter    完全没有 frontmatter（Dataview 查不到）

解析规则与 Obsidian 一致：`[[名]]` 先按文件名匹配，再按库内相对路径匹配。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from typing import Iterable, Optional

__all__ = ["audit_library", "AuditReport", "fix_backticks"]

# [[目标]] / [[目标|别名]] / [[目标#小节]]
_WIKILINK_RE = re.compile(r"\[\[([^\]\n]+?)\]\]")
# 出现在正文里、却指向真实文件的「说明性词」——命中即视为幻影节点
DEFAULT_PHANTOM_WORDS = ("双链",)
# 索引页判定
_INDEX_KEYWORDS = ("总索引", "总览", "MOC", "总书库")
# 不是「书」的目录：工具/插件/回收站/稿本工作区
# 只排除确定不是笔记内容的目录；.开头的目录（.obsidian/.trash/.omo）统一跳过
_SKIP_DIRS = {"node_modules"}


@dataclass
class AuditReport:
    root: str
    vault_root: str = ""
    single_book: bool = False
    books: dict = field(default_factory=dict)          # 书名 -> {file_count, index}
    dangling: list = field(default_factory=list)       # [(所在书, 文件, 行号, 目标)]
    path_local_only: list = field(default_factory=list)  # [(书, 文件, 行, 目标)] 只在「书目录当库根」时才通
    escaped_alias: list = field(default_factory=list)  # [(书, 文件, 行, 原始文本)] 用了 \| 做别名
    phantom: list = field(default_factory=list)        # [(所在书, 文件, 行号, 词)]
    duplicate_names: list = field(default_factory=list)  # [(名, [书...])]
    missing_index: list = field(default_factory=list)  # [书]
    bad_frontmatter: list = field(default_factory=list)  # [(文件, 错误)]
    no_frontmatter: list = field(default_factory=list)  # [文件]
    total_links: int = 0

    @property
    def ok(self) -> bool:
        return not (self.dangling or self.path_local_only or self.escaped_alias
                    or self.phantom or self.duplicate_names
                    or self.missing_index or self.bad_frontmatter)

    def to_dict(self) -> dict:
        return {
            "root": self.root,
            "vault_root": self.vault_root,
            "single_book": self.single_book,
            "ok": self.ok,
            "total_links": self.total_links,
            "books": self.books,
            "dangling": [
                {"book": b, "file": f, "line": l, "target": t}
                for b, f, l, t in self.dangling
            ],
            "path_local_only": [
                {"book": b, "file": f, "line": l, "target": t}
                for b, f, l, t in self.path_local_only
            ],
            "escaped_alias": [
                {"book": b, "file": f, "line": l, "raw": r}
                for b, f, l, r in self.escaped_alias
            ],
            "phantom": [
                {"book": b, "file": f, "line": l, "word": w}
                for b, f, l, w in self.phantom
            ],
            "duplicate_names": [
                {"name": n, "books": books} for n, books in self.duplicate_names
            ],
            "missing_index": self.missing_index,
            "bad_frontmatter": [{"file": f, "error": e} for f, e in self.bad_frontmatter],
            "no_frontmatter": self.no_frontmatter,
            "counts": {
                "dangling": len(self.dangling),
                "path_local_only": len(self.path_local_only),
                "escaped_alias": len(self.escaped_alias),
                "phantom": len(self.phantom),
                "duplicate_names": len(self.duplicate_names),
                "missing_index": len(self.missing_index),
                "bad_frontmatter": len(self.bad_frontmatter),
                "no_frontmatter": len(self.no_frontmatter),
            },
        }

    def summary(self) -> str:
        c = self.to_dict()["counts"]
        if self.ok:
            return (f"✅ 链接体检通过：{len(self.books)} 本书、{self.total_links} 条双链，"
                    f"无断链/幻影/重名/缺索引。")
        parts = [f"⚠️ 链接体检发现 {sum(c.values())} 类问题（{len(self.books)} 本书、"
                 f"{self.total_links} 条双链）："]
        if c["dangling"]:
            parts.append(f"  - 断链 {c['dangling']} 个目标")
        if c["path_local_only"]:
            parts.append(f"  - 路径式链接 {c['path_local_only']} 个只在「书目录当库根」时可用"
                         f"（当前库根 {self.vault_root}）")
        if c["escaped_alias"]:
            parts.append(f"  - 别名用了 `\\|` 转义 {c['escaped_alias']} 处（Obsidian 应直接写 |）")
        if c["phantom"]:
            parts.append(f"  - 幻影双链 {c['phantom']} 处（说明性文字里的 [[双链]] 应加反引号）")
        if c["duplicate_names"]:
            parts.append(f"  - 跨书同名卡 {c['duplicate_names']} 组")
        if c["missing_index"]:
            parts.append(f"  - 缺总索引的库 {c['missing_index']} 个")
        if c["bad_frontmatter"]:
            parts.append(f"  - frontmatter 解析失败 {c['bad_frontmatter']} 个")
        return "\n".join(parts)


def _iter_files(root: str) -> Iterable[str]:
    """遍历库内所有文件（双链目标可以是 md，也可以是图片/PDF/Excalidraw）。"""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if d not in _SKIP_DIRS and not d.startswith(".")]
        for fn in filenames:
            yield os.path.join(dirpath, fn)


def _iter_md(root: str) -> Iterable[str]:
    for p in _iter_files(root):
        if p.endswith(".md"):
            yield p


def _book_of(root: str, path: str, single: bool = False) -> str:
    """path 属于 root 下的哪本书目录；不在 root 内（或就在根层）返回 ""。"""
    if single:
        return ""
    rel = os.path.relpath(os.path.abspath(path), root)
    if rel.startswith("..") or os.path.isabs(rel) or os.sep not in rel:
        return ""
    return rel.split(os.sep)[0]


def _is_single_book_vault(root: str) -> bool:
    """
    root 是不是「一本书的 vault」而不是「多本书的库根」。

    判据：只要有子目录自己也放了总索引文件，就是库根（子目录 = 一本书）；
    否则若 root 顶层有总索引，就是单本书。
    注意：库级 MOC（如 `读书笔记·总书库.md`）也含索引关键词，只看顶层会误判成单本书。
    """
    try:
        entries = os.listdir(root)
    except OSError:
        return False
    for entry in entries:
        sub = os.path.join(root, entry)
        if entry.startswith(".") or not os.path.isdir(sub):
            continue
        try:
            if any(fn.endswith(".md") and any(k in fn[:-3] for k in _INDEX_KEYWORDS)
                   for fn in os.listdir(sub)):
                return False
        except OSError:
            continue
    return any(fn.endswith(".md") and any(k in fn[:-3] for k in _INDEX_KEYWORDS)
               for fn in entries)


def _find_vault_root(root: str) -> str:
    """
    向上找真正的 Obsidian 库根（含 .obsidian 的目录）。找不到就退回 root。
    这一点很关键：路径式双链 `[[人物卡/天罡/宋江]]` 只在「库根 = 书目录」时成立，
    若真正的库根在上层，这类链接在 Obsidian 里会全部失效。
    """
    p = os.path.abspath(root)
    while True:
        if os.path.isdir(os.path.join(p, ".obsidian")):
            return p
        parent = os.path.dirname(p)
        if parent == p:
            return os.path.abspath(root)
        p = parent


def _read_frontmatter(text: str):
    """返回 (是否有 frontmatter, YAML 文本, 错误)。不依赖 PyYAML。"""
    if not text.startswith("---"):
        return False, "", None
    end = text.find("\n---", 3)
    if end < 0:
        return True, text[3:], "缺少结束的 ---"
    body = text[3:end]
    try:
        import yaml
    except ImportError:
        return True, body, None          # 没装 PyYAML 就跳过 YAML 语义校验
    try:
        yaml.safe_load(body)
        return True, body, None
    except Exception as e:                # noqa: BLE001 - 报告任何解析失败
        return True, body, str(e).splitlines()[0]


def audit_library(root: str, book: Optional[str] = None,
                  phantom_words: Iterable[str] = DEFAULT_PHANTOM_WORDS) -> AuditReport:
    """
    体检一个「读书笔记」库。book 给定时只分析那本书（但仍按全库解析链接，
    避免把合法的跨书双链误判为断链）。
    """
    root = os.path.abspath(os.path.expanduser(root))
    single = _is_single_book_vault(root)
    vault_root = _find_vault_root(root)
    phantom_words = tuple(w for w in phantom_words if w)
    report = AuditReport(root=root, vault_root=vault_root, single_book=single)

    # 全库索引：文件名 -> {书目录}
    stems: dict = {}
    # 三种路径基准：真实 Obsidian 库根 / 读书笔记库根 / 单本书目录（把书当库打开时）
    vault_paths: set = set()
    lib_paths: set = set()
    book_paths: set = set()
    # 附件（图片/PDF/Excalidraw）由 Obsidian 按全库解析，所以要索引到真实库根
    scan_roots = [root] if vault_root == root else [root, vault_root]
    for p in (f for r in scan_roots for f in _iter_files(r)):
        fname = os.path.basename(p)
        b = _book_of(root, p, single) if p.endswith(".md") else ""
        if p.endswith(".md"):
            stems.setdefault(fname[:-3], set()).add(b)         # 笔记按不含 .md 的名字
        else:
            stems.setdefault(fname, set()).add("")             # 附件按完整文件名
        for base, bucket in ((vault_root, vault_paths), (root, lib_paths)):
            rel = os.path.relpath(p, base)
            bucket.add(rel)
            bucket.add(rel.replace(os.sep, "/"))
            if p.endswith(".md"):
                bucket.add(rel[:-3])
                bucket.add(rel[:-3].replace(os.sep, "/"))
        if b:
            rel = os.path.relpath(p, os.path.join(root, b))
            book_paths.add(rel)
            book_paths.add(rel.replace(os.sep, "/"))
            if p.endswith(".md"):
                book_paths.add(rel[:-3])
                book_paths.add(rel[:-3].replace(os.sep, "/"))

    # 每本书的文件数与总索引（索引必须在书库子目录的根层）
    if single:
        info = report.books.setdefault(os.path.basename(root) or "(本书)",
                                       {"file_count": 0, "index": None})
        for p in _iter_md(root):
            info["file_count"] += 1
            stem = os.path.basename(p)[:-3]
            if os.sep not in os.path.relpath(p, root) and any(
                    k in stem for k in _INDEX_KEYWORDS) and info["index"] is None:
                info["index"] = stem
    else:
        for p in _iter_md(root):
            b = _book_of(root, p, single)
            if not b:
                continue
            info = report.books.setdefault(b, {"file_count": 0, "index": None})
            info["file_count"] += 1
            if os.sep not in os.path.relpath(p, os.path.join(root, b)):
                stem = os.path.basename(p)[:-3]
                if info["index"] is None and any(k in stem for k in _INDEX_KEYWORDS):
                    info["index"] = stem
    report.missing_index = sorted(b for b, i in report.books.items() if i["index"] is None)

    # 扫描正文
    for p in _iter_md(root):
        b = _book_of(root, p, single)
        if book and b != book:
            continue
        try:
            text = open(p, encoding="utf-8", errors="ignore").read()
        except OSError as e:
            report.bad_frontmatter.append((os.path.relpath(p, root), f"读取失败：{e}"))
            continue

        has_fm, _body, err = _read_frontmatter(text)
        if err:
            report.bad_frontmatter.append((os.path.relpath(p, root), err))
        elif not has_fm:
            report.no_frontmatter.append(os.path.relpath(p, root))

        line_starts = [0]
        for i, ch in enumerate(text):
            if ch == "\n":
                line_starts.append(i + 1)

        for m in _WIKILINK_RE.finditer(text):
            raw = m.group(1).strip()
            target = raw.split("|")[0].split("#")[0].strip()
            if not target:
                continue
            # 反引号里的 [[...]] 是代码/说明，不是链接；Obsidian 也不会渲染成双链
            before = text[m.start() - 1] if m.start() > 0 else ""
            after = text[m.end()] if m.end() < len(text) else ""
            if before == "`" and after == "`":
                continue
            report.total_links += 1
            line = _line_of(line_starts, m.start())

            # 幻影节点：说明性散文里裸写的词，而不是真的想链接
            if target in phantom_words:
                report.phantom.append((b, os.path.relpath(p, root), line, target))
                continue

            if target in stems:
                continue
            norm = target.replace("\\", "/")
            if norm in vault_paths:
                continue
            if norm in lib_paths or norm in book_paths:
                # 只有把「书目录」当库根时才解析得到 —— 换到真实库根就断
                report.path_local_only.append((b, os.path.relpath(p, root), line, target))
                continue
            # `[[卡片名\|显示名]]`：反斜杠会被当成目标名的一部分，整条链接失效
            if "\\|" in raw:
                report.escaped_alias.append((b, os.path.relpath(p, root), line, f"[[{raw}]]"))
                continue
            report.dangling.append((b, os.path.relpath(p, root), line, target))

    # 跨书同名卡
    dupes = {n: sorted(bs - {""}) for n, bs in stems.items() if len(bs - {""}) > 1}
    report.duplicate_names = sorted(dupes.items())
    return report


def _line_of(line_starts: list, offset: int) -> int:
    lo, hi = 0, len(line_starts) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if line_starts[mid] <= offset:
            lo = mid
        else:
            hi = mid - 1
    return lo + 1


def fix_backticks(root: str, phantom_words: Iterable[str] = DEFAULT_PHANTOM_WORDS,
                  dry_run: bool = True) -> list:
    """
    给散文里的幻影双链加反引号（显式 opt-in，默认 dry-run）。
    返回 [(相对路径, 行号, 改动前, 改动后)]。
    """
    root = os.path.abspath(os.path.expanduser(root))
    words = tuple(w for w in phantom_words if w)
    changes = []
    for p in _iter_md(root):
        text = open(p, encoding="utf-8", errors="ignore").read()
        new = text
        for w in words:
            pattern = re.compile(r"(?<!`)\[\[" + re.escape(w) + r"\]\](?!`)")
            for m in pattern.finditer(new):
                line = new.count("\n", 0, m.start()) + 1
                changes.append((os.path.relpath(p, root), line,
                                f"[[{w}]]", f"`{w}`"))
            new = pattern.sub(lambda _m, _w=w: f"`{_w}`", new)
        if new != text and not dry_run:
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(new)
    return changes


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="link_audit",
        description="读书笔记库链接体检：断链 / 幻影双链 / 跨书同名卡 / 缺索引")
    ap.add_argument("root", help="读书笔记库目录")
    ap.add_argument("--book", help="只检查某一本书的子目录")
    ap.add_argument("--json", action="store_true", help="输出机读 JSON")
    ap.add_argument("--fix-backticks", action="store_true",
                    help="把散文里的裸 [[双链]] 改写成 `双链`（会改写文件）")
    ap.add_argument("--phantom", action="append", default=None,
                    help=f"追加幻影词，默认 {list(DEFAULT_PHANTOM_WORDS)}")
    ap.add_argument("--strict", action="store_true", help="有问题时以退出码 1 结束")
    args = ap.parse_args(argv)

    words = list(DEFAULT_PHANTOM_WORDS) + (args.phantom or [])
    report = audit_library(args.root, book=args.book, phantom_words=words)

    if args.fix_backticks:
        changes = fix_backticks(args.root, words, dry_run=False)
        print(f"已给 {len(changes)} 处幻影双链加反引号")
        for rel, line, before, after in changes[:10]:
            print(f"  {rel}:{line}  {before} → {after}")
        report = audit_library(args.root, book=args.book, phantom_words=words)

    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(report.summary())
        if report.dangling:
            print("\n断链（拼写错误，或卡片确实没生成）：")
            for b, f, line, t in report.dangling[:20]:
                print(f"  {b or '(根)'} / {f}:{line} → [[{t}]]")
            if len(report.dangling) > 20:
                print(f"  …… 其余 {len(report.dangling) - 20} 处见 --json")
        if report.path_local_only:
            print(f"\n路径式链接（当前库根 {report.vault_root}，这些路径相对书目录才成立）：")
            for b, f, line, t in report.path_local_only[:10]:
                print(f"  {b or '(根)'} / {f}:{line} → [[{t}]]")
            if len(report.path_local_only) > 10:
                print(f"  …… 其余 {len(report.path_local_only) - 10} 处见 --json")
            print("  修法：改成纯文件名 [[宋江]]，或写成库根相对的完整路径。")
        if report.escaped_alias:
            print("\n别名误用 \\|（目标名尾部多了反斜杠，链接失效）：")
            for b, f, line, raw in report.escaped_alias[:10]:
                print(f"  {b or '(根)'} / {f}:{line} → {raw}")
            print("  修法：`[[卡片名|显示名]]`，竖线前不要加反斜杠。")
        if report.phantom:
            print("\n幻影双链（说明性文字，建议加反引号或去掉方括号）：")
            for b, f, line, w in report.phantom[:10]:
                print(f"  {b or '(根)'} / {f}:{line} → [[{w}]]")
        if report.duplicate_names:
            print("\n跨书同名卡（双链会歧义）：")
            for n, books in report.duplicate_names[:10]:
                print(f"  {n} → {books}")
        if report.missing_index:
            print(f"\n缺总索引的库：{report.missing_index}")
        if report.bad_frontmatter:
            print("\nfrontmatter 解析失败：")
            for f, e in report.bad_frontmatter[:10]:
                print(f"  {f} → {e}")

    return 0 if (report.ok or not args.strict) else 1


if __name__ == "__main__":
    sys.exit(main())
