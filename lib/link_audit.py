# -*- coding: utf-8 -*-
"""Read-only link, naming and frontmatter audit for a reading-notes library."""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from typing import Iterable, Optional

from obsidian_rules import (
    canonical_book_name,
    iter_wikilinks,
    parse_frontmatter,
    sanitize_component,
    validate_frontmatter,
)

__all__ = ["audit_library", "AuditReport", "fix_backticks", "migration_plan"]

DEFAULT_PHANTOM_WORDS = ("双链",)
_INDEX_KEYWORDS = ("总索引", "总览", "MOC", "总书库")
_SKIP_DIRS = {"node_modules"}
_GLOBAL_DIR = "概念卡"


@dataclass
class AuditReport:
    root: str
    vault_root: str = ""
    single_book: bool = False
    books: dict = field(default_factory=dict)
    dangling: list = field(default_factory=list)
    path_local_only: list = field(default_factory=list)
    escaped_alias: list = field(default_factory=list)
    unescaped_table_alias: list = field(default_factory=list)
    phantom: list = field(default_factory=list)
    duplicate_names: list = field(default_factory=list)
    missing_index: list = field(default_factory=list)
    bad_frontmatter: list = field(default_factory=list)
    no_frontmatter: list = field(default_factory=list)
    schema_errors: list = field(default_factory=list)
    schema_warnings: list = field(default_factory=list)
    provenance_issues: list = field(default_factory=list)
    total_links: int = 0

    @property
    def ok(self) -> bool:
        return not (
            self.dangling
            or self.path_local_only
            or self.escaped_alias
            or self.unescaped_table_alias
            or self.phantom
            or self.duplicate_names
            or self.missing_index
            or self.bad_frontmatter
            or self.no_frontmatter
            or self.schema_errors
            or self.provenance_issues
        )

    def to_dict(self) -> dict:
        return {
            "root": self.root,
            "vault_root": self.vault_root,
            "single_book": self.single_book,
            "ok": self.ok,
            "total_links": self.total_links,
            "books": self.books,
            "dangling": [
                {"book": b, "file": f, "line": line, "target": target}
                for b, f, line, target in self.dangling
            ],
            "path_local_only": [
                {"book": b, "file": f, "line": line, "target": target}
                for b, f, line, target in self.path_local_only
            ],
            "escaped_alias": [
                {"book": b, "file": f, "line": line, "raw": raw}
                for b, f, line, raw in self.escaped_alias
            ],
            "unescaped_table_alias": [
                {"book": b, "file": f, "line": line, "raw": raw}
                for b, f, line, raw in self.unescaped_table_alias
            ],
            "phantom": [
                {"book": b, "file": f, "line": line, "word": word}
                for b, f, line, word in self.phantom
            ],
            "duplicate_names": [
                {"name": name, "files": files} for name, files in self.duplicate_names
            ],
            "missing_index": self.missing_index,
            "bad_frontmatter": [
                {"file": file, "error": error}
                for file, error in self.bad_frontmatter
            ],
            "no_frontmatter": self.no_frontmatter,
            "schema_errors": [
                {"file": file, "error": error}
                for file, error in self.schema_errors
            ],
            "schema_warnings": [
                {"file": file, "warning": warning}
                for file, warning in self.schema_warnings
            ],
            "provenance_issues": [
                {"file": file, "issue": issue}
                for file, issue in self.provenance_issues
            ],
            "counts": {
                "dangling": len(self.dangling),
                "path_local_only": len(self.path_local_only),
                "escaped_alias": len(self.escaped_alias),
                "unescaped_table_alias": len(self.unescaped_table_alias),
                "phantom": len(self.phantom),
                "duplicate_names": len(self.duplicate_names),
                "missing_index": len(self.missing_index),
                "bad_frontmatter": len(self.bad_frontmatter),
                "no_frontmatter": len(self.no_frontmatter),
                "schema_errors": len(self.schema_errors),
                "schema_warnings": len(self.schema_warnings),
                "provenance_issues": len(self.provenance_issues),
            },
        }

    def summary(self) -> str:
        counts = self.to_dict()["counts"]
        errors = sum(v for k, v in counts.items() if k != "schema_warnings")
        if self.ok:
            suffix = (
                f"，另有 {counts['schema_warnings']} 条 schema 警告"
                if counts["schema_warnings"]
                else ""
            )
            return (
                f"链接体检通过：{len(self.books)} 本书、{self.total_links} 条双链{suffix}。"
            )
        parts = [
            f"链接体检发现 {errors} 项需处理的问题"
            f"（{len(self.books)} 本书、{self.total_links} 条双链）："
        ]
        labels = (
            ("dangling", "断链"),
            ("path_local_only", "只在书目录作为库根时可用的路径式链接"),
            ("escaped_alias", "表格之外误用 \\| 的别名链接"),
            ("unescaped_table_alias", "表格内未转义 | 的别名链接"),
            ("phantom", "幻影双链"),
            ("duplicate_names", "同名笔记组"),
            ("missing_index", "缺总索引的书"),
            ("bad_frontmatter", "frontmatter 解析失败"),
            ("no_frontmatter", "缺少 frontmatter"),
            ("schema_errors", "frontmatter schema 错误"),
            ("provenance_issues", "政策来源尚未完成核验"),
        )
        for key, label in labels:
            if counts[key]:
                parts.append(f"  - {label}：{counts[key]}")
        return "\n".join(parts)


def _iter_files(root: str) -> Iterable[str]:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            name for name in dirnames
            if name not in _SKIP_DIRS and not name.startswith(".")
        ]
        for filename in filenames:
            yield os.path.join(dirpath, filename)


def _iter_md(root: str) -> Iterable[str]:
    for path in _iter_files(root):
        if path.endswith(".md"):
            yield path


def _book_of(root: str, path: str, single: bool = False) -> str:
    if single:
        return ""
    rel = os.path.relpath(os.path.abspath(path), root)
    if rel.startswith("..") or os.path.isabs(rel) or os.sep not in rel:
        return ""
    top = rel.split(os.sep)[0]
    return "" if top == _GLOBAL_DIR else top


def _is_single_book_vault(root: str) -> bool:
    try:
        entries = os.listdir(root)
    except OSError:
        return False
    for entry in entries:
        sub = os.path.join(root, entry)
        if entry.startswith(".") or not os.path.isdir(sub):
            continue
        try:
            if any(
                filename.endswith(".md")
                and any(key in filename[:-3] for key in _INDEX_KEYWORDS)
                for filename in os.listdir(sub)
            ):
                return False
        except OSError:
            continue
    return any(
        filename.endswith(".md")
        and any(key in filename[:-3] for key in _INDEX_KEYWORDS)
        for filename in entries
    )


def _find_vault_root(root: str) -> str:
    current = os.path.abspath(root)
    while True:
        if os.path.isdir(os.path.join(current, ".obsidian")):
            return current
        parent = os.path.dirname(current)
        if parent == current:
            return os.path.abspath(root)
        current = parent


def _is_index(stem: str) -> bool:
    return any(keyword in stem for keyword in _INDEX_KEYWORDS)


def audit_library(
    root: str,
    book: Optional[str] = None,
    phantom_words: Iterable[str] = DEFAULT_PHANTOM_WORDS,
) -> AuditReport:
    """Audit a library while retaining the real Obsidian vault root."""
    root = os.path.abspath(os.path.expanduser(root))
    single = _is_single_book_vault(root)
    vault_root = _find_vault_root(root)
    phantom_words = tuple(word for word in phantom_words if word)
    report = AuditReport(root=root, vault_root=vault_root, single_book=single)

    names: dict[str, list[str]] = {}
    vault_paths: set[str] = set()
    lib_paths: set[str] = set()
    book_paths: set[str] = set()
    scan_roots = [root] if vault_root == root else [root, vault_root]
    seen_files: set[str] = set()
    for scan_root in scan_roots:
        for path in _iter_files(scan_root):
            absolute = os.path.abspath(path)
            if absolute in seen_files:
                continue
            seen_files.add(absolute)
            filename = os.path.basename(path)
            book_name = _book_of(root, path, single) if path.endswith(".md") else ""
            name = filename[:-3] if path.endswith(".md") else filename
            names.setdefault(name, []).append(os.path.relpath(path, root))
            for base, bucket in ((vault_root, vault_paths), (root, lib_paths)):
                rel = os.path.relpath(path, base)
                bucket.add(rel)
                bucket.add(rel.replace(os.sep, "/"))
                if path.endswith(".md"):
                    bucket.add(rel[:-3])
                    bucket.add(rel[:-3].replace(os.sep, "/"))
            if book_name:
                rel = os.path.relpath(path, os.path.join(root, book_name))
                book_paths.add(rel)
                book_paths.add(rel.replace(os.sep, "/"))
                if path.endswith(".md"):
                    book_paths.add(rel[:-3])
                    book_paths.add(rel[:-3].replace(os.sep, "/"))

    if single:
        report.books[os.path.basename(root) or "(本书)"] = {"file_count": 0, "index": None}
    for path in _iter_md(root):
        book_name = _book_of(root, path, single)
        if book_name is None:
            continue
        info_key = os.path.basename(root) or "(本书)" if single else book_name
        if not info_key and not single:
            continue
        info = report.books.setdefault(info_key, {"file_count": 0, "index": None})
        info["file_count"] += 1
        relative = os.path.relpath(path, root if not single else root)
        at_book_root = os.sep not in relative if single else relative.count(os.sep) == 1
        stem = os.path.basename(path)[:-3]
        if at_book_root and _is_index(stem) and info["index"] is None:
            info["index"] = stem
    report.missing_index = sorted(
        book_name for book_name, info in report.books.items() if info["index"] is None
    )

    modes_by_book: dict[str, set[str]] = {}
    for path in _iter_md(root):
        book_name = _book_of(root, path, single)
        if book:
            target_book = os.path.basename(root) if single else book_name
            if target_book != book:
                continue
        try:
            with open(path, encoding="utf-8", errors="ignore") as handle:
                text = handle.read()
        except OSError as exc:
            report.bad_frontmatter.append((os.path.relpath(path, root), f"读取失败：{exc}"))
            continue

        has_frontmatter, data, error = parse_frontmatter(text)
        if error:
            report.bad_frontmatter.append((os.path.relpath(path, root), error))
        elif not has_frontmatter:
            report.no_frontmatter.append(os.path.relpath(path, root))
        else:
            kind = "index" if _is_index(os.path.basename(path)[:-3]) else "card"
            schema_errors, schema_warnings, provenance = validate_frontmatter(data, kind=kind)
            display = os.path.relpath(path, root)
            report.schema_errors.extend((display, msg) for msg in schema_errors)
            report.schema_warnings.extend((display, msg) for msg in schema_warnings)
            report.provenance_issues.extend((display, msg) for msg in provenance)
            if kind == "card":
                owner = book_name or "(根)"
                prepared = modes_by_book.setdefault(owner, set())
                for mode_key in ("章号", "篇号"):
                    if mode_key in data:
                        prepared.add(mode_key)

        for token in iter_wikilinks(text):
            display = os.path.relpath(path, root)
            if token.alias_escaped and not token.in_table:
                report.escaped_alias.append(
                    (book_name, display, token.line, f"[[{token.inner}]]")
                )
                continue
            if token.display is not None and token.in_table and not token.alias_escaped:
                report.unescaped_table_alias.append(
                    (book_name, display, token.line, f"[[{token.inner}]]")
                )
            report.total_links += 1
            if token.target in phantom_words:
                report.phantom.append((book_name, display, token.line, token.target))
                continue
            if token.target in names:
                continue
            target = token.target.replace("\\", "/")
            if target in vault_paths:
                continue
            if target in lib_paths or target in book_paths:
                report.path_local_only.append(
                    (book_name, display, token.line, token.target)
                )
                continue
            report.dangling.append((book_name, display, token.line, token.target))

    for owner, modes in sorted(modes_by_book.items()):
        if {"章号", "篇号"} <= modes:
            report.schema_errors.append(
                (owner, "同一本书混用了 章号 与 篇号，按章排序会分裂")
            )

    report.duplicate_names = sorted(
        (name, sorted(paths)) for name, paths in names.items() if len(paths) > 1
    )
    return report


def fix_backticks(
    root: str,
    phantom_words: Iterable[str] = DEFAULT_PHANTOM_WORDS,
    dry_run: bool = True,
    book: Optional[str] = None,
) -> list:
    """Wrap prose phantom links in backticks without touching code examples."""
    root = os.path.abspath(os.path.expanduser(root))
    single = _is_single_book_vault(root)
    words = tuple(word for word in phantom_words if word)
    changes = []
    for path in _iter_md(root):
        book_name = _book_of(root, path, single)
        target_book = os.path.basename(root) if single else book_name
        if book and target_book != book:
            continue
        with open(path, encoding="utf-8", errors="ignore") as handle:
            text = handle.read()
        replacements = []
        for token in iter_wikilinks(text):
            if token.target in words and token.display is None and not token.is_embed:
                replacements.append((token.start, token.end, f"`{token.target}`"))
                changes.append(
                    (
                        os.path.relpath(path, root),
                        token.line,
                        f"[[{token.inner}]]",
                        f"`{token.target}`",
                    )
                )
        if not replacements or dry_run:
            continue
        new_text = text
        for start, end, replacement in reversed(replacements):
            new_text = new_text[:start] + replacement + new_text[end:]
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(new_text)
    return changes


def migration_plan(root: str) -> list[dict]:
    """List explicit, non-destructive anchor migration proposals."""
    root = os.path.abspath(os.path.expanduser(root))
    files_by_stem: dict[str, list[str]] = {}
    for path in _iter_md(root):
        stem = os.path.basename(path)[:-3]
        files_by_stem.setdefault(stem, []).append(path)
    proposals = []
    for stem, paths in sorted(files_by_stem.items()):
        candidates = []
        for path in paths:
            relative = os.path.relpath(path, root)
            parts = relative.split(os.sep)
            book = parts[0] if len(parts) > 1 else ""
            if book in {"", "概念卡"} or _is_index(stem):
                continue
            with open(path, encoding="utf-8", errors="ignore") as handle:
                has_frontmatter, data, error = parse_frontmatter(handle.read())
            typed_card = has_frontmatter and not error and bool(data.get("类型"))
            improperly_namespaced = typed_card and not stem.startswith(f"{book}·")
            if len(paths) > 1 or improperly_namespaced:
                candidates.append(path)
        if not candidates:
            continue
        within_book: dict[str, int] = {}
        for path in paths:
            relative = os.path.relpath(path, root)
            book = relative.split(os.sep)[0] if os.sep in relative else "根目录"
            within_book[book] = within_book.get(book, 0) + 1
        for path in sorted(set(candidates)):
            relative = os.path.relpath(path, root)
            parts = relative.split(os.sep)
            book = parts[0] if len(parts) > 1 else "根目录"
            label = stem
            if within_book[book] > 1:
                parent = os.path.basename(os.path.dirname(path))
                label = f"{sanitize_component(parent)}·{stem}"
            anchor = (
                canonical_book_name(book, label)
                if book != "根目录"
                else canonical_book_name("多书库", label)
            )
            proposals.append(
                {
                    "name": stem,
                    "file": relative.replace(os.sep, "/"),
                    "book": book,
                    "proposed_anchor": anchor,
                    "proposed_file": os.path.join(
                        os.path.dirname(relative), f"{anchor}.md"
                    ).replace(os.sep, "/"),
                    "requires_link_review": len(paths) > 1,
                }
            )
    return proposals


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="link_audit",
        description="读书笔记库体检：链接 / 重名 / 缺索引 / frontmatter schema",
    )
    parser.add_argument("root", help="读书笔记库目录")
    parser.add_argument("--book", help="只检查并修复某一本书")
    parser.add_argument("--json", action="store_true", help="只输出机读 JSON")
    parser.add_argument(
        "--fix-backticks",
        action="store_true",
        help="把散文里的裸 [[双链]] 改写成 `双链`（显式改写）",
    )
    parser.add_argument(
        "--phantom",
        action="append",
        default=None,
        help=f"追加幻影词，默认 {list(DEFAULT_PHANTOM_WORDS)}",
    )
    parser.add_argument("--strict", action="store_true", help="有问题时退出码为 1")
    parser.add_argument(
        "--migration-plan",
        action="store_true",
        help="只输出同名锚点的迁移建议，不改名、不改链接",
    )
    args = parser.parse_args(argv)

    words = list(DEFAULT_PHANTOM_WORDS) + (args.phantom or [])
    if args.migration_plan:
        proposals = migration_plan(args.root)
        if args.json:
            print(json.dumps(proposals, ensure_ascii=False, indent=2))
        else:
            print(f"建议迁移 {len(proposals)} 个同名文件；本命令不会自动改名：")
            for item in proposals:
                print(
                    f"  {item['file']} → {item['proposed_file']}"
                    f"（锚点 {item['proposed_anchor']}）"
                )
        return 0

    changes = []
    if args.fix_backticks:
        changes = fix_backticks(
            args.root, words, dry_run=False, book=args.book
        )
    report = audit_library(args.root, book=args.book, phantom_words=words)

    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        if changes:
            print(f"已给 {len(changes)} 处幻影双链加反引号")
            for relative, line, before, after in changes[:10]:
                print(f"  {relative}:{line}  {before} → {after}")
        print(report.summary())
        sections = (
            ("断链：", report.dangling, lambda row: row[3]),
            ("路径式链接：", report.path_local_only, lambda row: row[3]),
            ("普通正文中的 \\| 别名：", report.escaped_alias, lambda row: row[3]),
            ("表格内未转义的 | 别名：", report.unescaped_table_alias, lambda row: row[3]),
            ("幻影双链：", report.phantom, lambda row: row[3]),
            ("同名笔记：", report.duplicate_names, lambda row: row[0]),
            ("缺总索引：", report.missing_index, lambda row: row),
            ("frontmatter 解析失败：", report.bad_frontmatter, lambda row: row[0]),
            ("缺少 frontmatter：", report.no_frontmatter, lambda row: row),
            ("schema 错误：", report.schema_errors, lambda row: row[0]),
            ("政策来源待核验：", report.provenance_issues, lambda row: row[0]),
        )
        for title, rows, mapper in sections:
            if not rows:
                continue
            print(f"\n{title}")
            for row in rows[:20]:
                print(f"  {mapper(row)}")
            if len(rows) > 20:
                print(f"  …… 其余 {len(rows) - 20} 条见 --json")

    return 0 if (report.ok or not args.strict) else 1


if __name__ == "__main__":
    sys.exit(main())
