# -*- coding: utf-8 -*-
"""Safe, rerunnable generator for Obsidian reading-note vaults."""
from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass, replace
from typing import Iterable, Optional

from obsidian_rules import (
    canonical_book_name,
    iter_wikilinks,
    parse_frontmatter,
    rewrite_wikilink_targets,
    sanitize_component,
    validate_folder,
    validate_frontmatter,
    validate_name,
)

__all__ = [
    "Card",
    "BuildReport",
    "atomic_write_many",
    "build_index",
    "build_vault",
    "render_card",
    "render_links",
    "resolve_output_dir",
    "scan_library",
]

_MARKDOWN_LINK_RE = re.compile(r"\[\[([^\]\n|#]+)")
_GENERATED_START = "<!-- reading-notes:generated:start -->"
_GENERATED_END = "<!-- reading-notes:generated:end -->"
_MANUAL_START = "<!-- reading-notes:manual:start -->"
_MANUAL_END = "<!-- reading-notes:manual:end -->"
_CROSS_HEADING = "## 🌏 跨书联结"
_MANUAL_HEADING = "## 📝 手工笔记"


@dataclass(frozen=True)
class Card:
    """One card. Book-scoped anchors are namespaced by default."""

    folder: str = ""
    name: str = ""
    sections: tuple = ()
    frontmatter: Optional[dict] = None
    links: Optional[dict] = None
    nav: tuple = ()
    tags: tuple = ()
    aliases: tuple = ()
    scope: str = "book"  # "book" or "global"

    def __post_init__(self):
        object.__setattr__(self, "sections", tuple(self.sections))
        object.__setattr__(self, "nav", tuple(self.nav))
        object.__setattr__(self, "tags", tuple(self.tags))
        object.__setattr__(self, "aliases", tuple(self.aliases))
        if self.scope not in {"book", "global"}:
            raise ValueError("Card.scope 只能是 'book' 或 'global'")


class BuildReport(str):
    """String-compatible path result with structured verification fields."""

    def __new__(
        cls,
        base_dir,
        written=None,
        skipped=None,
        index_path=None,
        unresolved_links=None,
        duplicates=None,
        warnings=None,
        schema_errors=None,
        schema_warnings=None,
        provenance_issues=None,
        migrations=None,
    ):
        obj = super().__new__(cls, base_dir)
        obj.base_dir = base_dir
        obj.written = list(written or [])
        obj.skipped = list(skipped or [])
        obj.index_path = index_path
        obj.unresolved_links = list(unresolved_links or [])
        obj.duplicates = list(duplicates or [])
        obj.warnings = list(warnings or [])
        obj.schema_errors = list(schema_errors or [])
        obj.schema_warnings = list(schema_warnings or [])
        obj.provenance_issues = list(provenance_issues or [])
        obj.migrations = list(migrations or [])
        return obj

    @property
    def ok(self) -> bool:
        return not (
            self.unresolved_links
            or self.duplicates
            or self.warnings
            or self.schema_errors
            or self.provenance_issues
            or self.migrations
        )


def resolve_output_dir(
    book_title: str,
    requested: str | None = None,
    *,
    environ: dict | None = None,
    default_library: str | None = None,
) -> str:
    """Resolve path with explicit path > library-root env > default."""
    if requested:
        return os.path.abspath(os.path.expanduser(requested))
    env = os.environ if environ is None else environ
    library = env.get("READING_NOTES_OBSIDIAN_OUTPUT_DIR")
    if not library:
        library = default_library or os.path.expanduser(
            "~/Documents/Obsidian Vault/读书笔记"
        )
    library = os.path.abspath(os.path.expanduser(library))
    return os.path.join(library, sanitize_component(book_title))


def _yaml_scalar_fallback(value) -> str:
    text = str(value)
    escaped = (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def _yaml_scalar(value) -> str:
    """Compatibility helper: always render one string scalar without ambiguity."""
    return _yaml_scalar_fallback(value)


def _render_frontmatter(frontmatter: dict | None) -> str:
    if not frontmatter:
        return ""
    try:
        import yaml
    except ImportError:
        yaml = None
    lines = ["---"]
    for key, value in frontmatter.items():
        if isinstance(value, (list, tuple)):
            items = [item for item in value if item not in (None, "")]
            if not items:
                lines.append(f"{key}: []")
                continue
            lines.append(f"{key}:")
            for item in items:
                lines.append(f"  - {_yaml_scalar_fallback(item)}")
            continue
        if yaml is not None:
            rendered = yaml.safe_dump(
                {str(key): value},
                allow_unicode=True,
                default_flow_style=False,
                sort_keys=False,
            ).strip()
            lines.append(rendered)
        else:
            lines.append(f"{key}: {_yaml_scalar_fallback(value)}")
    lines.append("---\n")
    return "\n".join(lines)


def _merge_list_field(frontmatter: dict, key: str, extra) -> None:
    if not extra:
        return
    existing = frontmatter.get(key)
    if existing is None or existing == "":
        frontmatter[key] = list(extra)
        return
    if isinstance(existing, str):
        existing = [existing]
    if not isinstance(existing, (list, tuple)):
        return
    merged = list(existing)
    for item in extra:
        if item not in merged:
            merged.append(item)
    frontmatter[key] = merged


def render_links(names) -> str:
    if isinstance(names, str):
        names = [names]
    names = [name for name in (names or []) if name]
    return "、".join(f"[[{name}]]" for name in names) if names else "（无）"


def render_card(
    card: Card,
    index_name: str,
    tags_in_frontmatter: bool = True,
    tags_in_body: bool = False,
    *,
    book_for_frontmatter: str | None = None,
) -> str:
    frontmatter = dict(card.frontmatter or {})
    if book_for_frontmatter and not frontmatter.get("书"):
        frontmatter["书"] = book_for_frontmatter
    if tags_in_frontmatter:
        _merge_list_field(frontmatter, "tags", list(card.tags))
    _merge_list_field(frontmatter, "aliases", list(card.aliases))

    parts = []
    rendered = _render_frontmatter(frontmatter)
    if rendered:
        parts.append(rendered)
    parts.append(f"# {card.name}\n")
    nav_anchors = []
    if index_name and index_name not in card.nav:
        nav_anchors.append(index_name)
    nav_anchors.extend(card.nav)
    if nav_anchors:
        parts.append("> " + " ｜ ".join(f"[[{anchor}]]" for anchor in nav_anchors) + "\n")
    for title, body in card.sections:
        parts.append(f"## {title}\n{body}\n")
    if card.links:
        for label, names in card.links.items():
            parts.append(f"## 🔗 {label}\n{render_links(names)}\n")
    if tags_in_body and card.tags:
        parts.append(" ".join(f"#{tag}" for tag in card.tags))
    return "\n".join(parts).rstrip() + "\n"


def build_index(
    index_name: str,
    intro: str,
    sections,
    cross_links=None,
    source_note=None,
    *,
    book_title: str | None = None,
) -> str:
    frontmatter = {
        "类型": "总索引",
        "书": book_title or index_name,
    }
    lines = [
        _render_frontmatter(frontmatter).rstrip(),
        _GENERATED_START,
        f"# {index_name}（MOC）",
        f"> {intro}",
    ]
    if source_note:
        lines.append(f"> ⚠️ {source_note}")
    for title, rows in sections:
        lines.extend((f"## {title}", *rows, ""))
    if cross_links:
        lines.extend((_CROSS_HEADING, *cross_links, ""))
        lines.append(
            "> 提示：多本书同处一个 Obsidian 库时，跨书链接可直接跳转，"
            "关系图谱会显示书与书之间的思想连接。"
        )
    lines.extend(
        (
            _GENERATED_END,
            "",
            _MANUAL_START,
            _MANUAL_HEADING,
            "",
            _MANUAL_END,
        )
    )
    return "\n".join(lines).rstrip() + "\n"


def _section(text: str, heading: str) -> str:
    lines = text.splitlines()
    try:
        start = next(
            idx for idx, line in enumerate(lines)
            if line.strip() == heading
        )
    except StopIteration:
        return ""
    end = len(lines)
    for idx in range(start + 1, len(lines)):
        if lines[idx].startswith("## "):
            end = idx
            break
    return "\n".join(lines[start:end]).strip()


def _cross_bullets(text: str) -> list[str]:
    section = _section(text, _CROSS_HEADING)
    if not section:
        return []
    return [
        line.rstrip() for line in section.splitlines()[1:]
        if line.strip() and not line.lstrip().startswith(">")
    ]


def _merge_cross_links(new_lines, existing: str | None) -> list[str]:
    merged = list(new_lines or [])
    seen = {line.strip() for line in merged}
    for line in _cross_bullets(existing or ""):
        if line.strip() not in seen:
            merged.append(line)
            seen.add(line.strip())
    return merged


def _between(text: str, start_marker: str, end_marker: str) -> str:
    start = text.find(start_marker)
    if start < 0:
        return ""
    start += len(start_marker)
    end = text.find(end_marker, start)
    return text[start:end].strip() if end >= 0 else ""


def _merge_manual(new: str, existing: str) -> str:
    old_manual = _between(existing, _MANUAL_START, _MANUAL_END)
    if not old_manual:
        old_manual = _section(existing, _MANUAL_HEADING)
    new_start = new.find(_MANUAL_START)
    new_end = new.find(_MANUAL_END)
    if new_start < 0 or new_end < 0:
        return new
    if not old_manual:
        old_manual = f"{_MANUAL_HEADING}\n"
    interior = f"\n{old_manual.strip()}\n\n"
    return new[:new_start + len(_MANUAL_START)] + interior + new[new_end:]


def _merge_index(existing: str, new: str) -> str:
    """Preserve manual sections while generated blocks stay replaceable."""
    if _MANUAL_START in existing and _MANUAL_END in existing:
        return _merge_manual(new, existing)
    merged = _merge_manual(new, existing)
    known = {
        _CROSS_HEADING,
        _MANUAL_HEADING,
        "## 🧭 核心概念",
        "## 📖 章节卡",
        "## 📚 按书型浏览",
    }
    headings = re.findall(r"(?m)^## .+$", new)
    extras = []
    for heading in re.findall(r"(?m)^## .+$", existing):
        if heading.strip() in known or heading in headings:
            continue
        extras.append(_section(existing, heading))
    if extras:
        manual = _between(merged, _MANUAL_START, _MANUAL_END)
        manual = (manual or _MANUAL_HEADING).rstrip() + "\n\n" + "\n\n".join(extras)
        merged = _merge_manual(merged, f"{_MANUAL_START}\n{manual}\n{_MANUAL_END}")
    return merged


def _canonicalize_cards(cards, book_title: str, index_name: str):
    book = sanitize_component(book_title)
    mapping: dict[str, str] = {}
    names: list[tuple[Card, str]] = []
    for card in cards:
        error = validate_name(card.name)
        if error:
            raise ValueError(error)
        anchor = card.name if card.scope == "global" else canonical_book_name(book, card.name)
        mapping[card.name] = anchor
        mapping.setdefault(anchor, anchor)
        names.append((card, anchor))

    mapping[index_name] = index_name
    canonical_cards = []
    for card, anchor in names:
        links = {}
        for label, targets in (card.links or {}).items():
            if isinstance(targets, str):
                targets = [targets]
            links[label] = [mapping.get(target, target) for target in targets]
        nav = [mapping.get(target, target) for target in card.nav]
        sections = [
            (title, rewrite_wikilink_targets(body, mapping))
            for title, body in card.sections
        ]
        canonical_cards.append(
            replace(
                card,
                name=anchor,
                sections=tuple(sections),
                links=links,
                nav=tuple(nav),
            )
        )
    return canonical_cards, mapping


def _rewrite_rows(rows, mapping):
    return [rewrite_wikilink_targets(row, mapping) for row in rows]


def scan_library(root: str) -> dict:
    """Return {note name: {book directories}} for compatibility."""
    result: dict[str, set[str]] = {}
    root = os.path.abspath(os.path.expanduser(root))
    if not os.path.isdir(root):
        return result
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if not name.startswith(".")]
        relative_dir = os.path.relpath(dirpath, root)
        book = relative_dir.split(os.sep)[0] if relative_dir != "." else ""
        for filename in filenames:
            if filename.endswith(".md"):
                result.setdefault(filename[:-3], set()).add(book)
    return result


def _library_files(root: str) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    root = os.path.abspath(os.path.expanduser(root))
    if not os.path.isdir(root):
        return result
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if not name.startswith(".")]
        for filename in filenames:
            if filename.endswith(".md"):
                result.setdefault(filename[:-3], []).append(
                    os.path.abspath(os.path.join(dirpath, filename))
                )
    return result


def _inside(root: str, target: str) -> bool:
    try:
        return os.path.commonpath([os.path.abspath(root), os.path.abspath(target)]) == os.path.abspath(root)
    except ValueError:
        return False


def atomic_write_many(items: list[tuple[str, str]]) -> None:
    """Stage every file first, replace atomically, and roll back on failure."""
    staged: list[tuple[str, str]] = []
    backups: dict[str, bytes | None] = {}
    replaced: list[str] = []
    try:
        for path, text in items:
            parent = os.path.dirname(path)
            os.makedirs(parent, exist_ok=True)
            fd, temporary = tempfile.mkstemp(prefix=".reading-notes-", dir=parent)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            staged.append((path, temporary))
            if os.path.exists(path):
                with open(path, "rb") as handle:
                    backups[path] = handle.read()
            else:
                backups[path] = None
        for path, temporary in staged:
            os.replace(temporary, path)
            replaced.append(path)
    except Exception:
        for path in reversed(replaced):
            original = backups.get(path)
            try:
                if original is None:
                    os.unlink(path)
                else:
                    with open(path, "wb") as handle:
                        handle.write(original)
            except OSError:
                pass
        raise
    finally:
        for _path, temporary in staged:
            if os.path.exists(temporary):
                os.unlink(temporary)


def _print_warnings(warnings: Iterable, limit: int = 10) -> None:
    warnings = list(warnings)
    if not warnings:
        return
    print(f"  自检发现 {len(warnings)} 项问题：")
    for warning in warnings[:limit]:
        print(f"    - {warning}")
    if len(warnings) > limit:
        print(f"    …… 其余 {len(warnings) - limit} 项见返回值")


def build_vault(
    base_dir,
    book_title,
    index_name,
    cards,
    index_intro,
    index_sections,
    cross_links=None,
    source_note=None,
    index_body=None,
    dry_run=False,
    overwrite=False,
    check_duplicates=True,
    *,
    library_dir=None,
    known_titles=None,
    strict=False,
    index_mode="merge",
    tags_in_frontmatter=True,
    tags_in_body=False,
    allow_legacy_anchors=False,
):
    """Build a vault after full preflight; existing content is no-clobber by default."""
    input_cards = list(cards or [])
    base_abs = os.path.abspath(os.path.expanduser(str(base_dir)))
    library_abs = (
        os.path.abspath(os.path.expanduser(str(library_dir)))
        if library_dir
        else None
    )
    if library_abs and not _inside(library_abs, base_abs):
        raise ValueError(
            f"base_dir 不在 library_dir 内：{base_abs!r} 不属于 {library_abs!r}"
        )
    book_key = sanitize_component(book_title)
    if index_name in {"总索引", "总览", "MOC"}:
        index_name = canonical_book_name(book_key, index_name)
    index_error = validate_name(index_name)
    if index_error:
        raise ValueError(f"总索引名无效：{index_error}")
    index_path = os.path.join(base_abs, f"{index_name}.md")
    if not _inside(base_abs, index_path):
        raise ValueError(f"总索引路径逃出 vault 根目录：{index_path!r}")

    canonical_cards, mapping = _canonicalize_cards(input_cards, book_key, index_name)
    problems: list[str] = []
    warnings: list[str] = []
    schema_errors: list[str] = []
    schema_warnings: list[str] = []
    provenance_issues: list[str] = []
    migrations: list[str] = []

    for original, canonical in zip(input_cards, canonical_cards):
        folder_error = validate_folder(original.folder)
        if folder_error:
            problems.append(folder_error)
        if original.scope == "global" and library_abs is None:
            warnings.append(
                f"全局概念卡 {canonical.name} 未指定 library_dir，只能落在当前书目录"
            )

    if check_duplicates:
        seen = {}
        for card in canonical_cards:
            if card.name in seen:
                problems.append(
                    f"卡片锚点重复：'{card.name}' 同时来自 {seen[card.name]!r} 和 {card.folder!r}"
                )
            seen[card.name] = card.folder
        if any(card.name == index_name for card in canonical_cards):
            problems.append(f"总索引名 '{index_name}' 与卡片锚点冲突")

    rows = [
        (title, _rewrite_rows(section_rows, mapping))
        for title, section_rows in (index_sections or [])
    ]
    links = _rewrite_rows(cross_links or [], mapping)
    known = {mapping.get(title, title) for title in (known_titles or ())}

    existing_index = None
    if os.path.exists(index_path):
        with open(index_path, encoding="utf-8") as handle:
            existing_index = handle.read()
    if index_mode == "merge" and existing_index:
        links = _merge_cross_links(links, existing_index)

    todo: list[tuple[str, str, Card]] = []
    for card in canonical_cards:
        if card.scope == "global":
            global_root = (
                os.path.join(library_abs, "概念卡")
                if library_abs
                else os.path.join(base_abs, "概念卡")
            )
            global_folder = card.folder
            if global_folder == "概念卡":
                global_folder = ""
            elif global_folder.startswith("概念卡/"):
                global_folder = global_folder[len("概念卡/"):]
            target_dir = (
                os.path.join(global_root, global_folder)
                if global_folder
                else global_root
            )
            boundary = library_abs or base_abs
            fm_book = "跨书概念"
        else:
            target_dir = os.path.join(base_abs, card.folder) if card.folder else base_abs
            boundary = base_abs
            fm_book = book_key
        target = os.path.abspath(os.path.join(target_dir, f"{card.name}.md"))
        if not _inside(boundary, target):
            problems.append(f"卡片路径越界：{target!r}（边界 {boundary!r}）")
        text = render_card(
            card,
            index_name,
            tags_in_frontmatter=tags_in_frontmatter,
            tags_in_body=tags_in_body,
            book_for_frontmatter=fm_book,
        )
        todo.append((target, text, card))

    final_index_body = index_body
    if final_index_body is None:
        final_index_body = build_index(
            index_name,
            index_intro,
            rows,
            links,
            source_note,
            book_title=book_key,
        )
    elif mappings := mapping:
        final_index_body = rewrite_wikilink_targets(final_index_body, mappings)
    if index_mode == "merge" and existing_index:
        final_index_body = _merge_index(existing_index, final_index_body)
    elif index_mode == "append" and existing_index and final_index_body not in existing_index:
        final_index_body = existing_index.rstrip() + "\n\n" + final_index_body

    for path, text, _card in todo:
        has_fm, data, error = parse_frontmatter(text)
        if error or not has_fm:
            schema_errors.append(f"{path}: {error or '缺少 frontmatter'}")
            continue
        errors, notes, provenance = validate_frontmatter(data, kind="card")
        schema_errors.extend(f"{path}: {message}" for message in errors)
        schema_warnings.extend(f"{path}: {message}" for message in notes)
        provenance_issues.extend(f"{path}: {message}" for message in provenance)
    has_fm, data, error = parse_frontmatter(final_index_body)
    if error or not has_fm:
        schema_errors.append(f"{index_path}: {error or '缺少 frontmatter'}")
    else:
        errors, notes, provenance = validate_frontmatter(data, kind="index")
        schema_errors.extend(f"{index_path}: {message}" for message in errors)
        schema_warnings.extend(f"{index_path}: {message}" for message in notes)
        provenance_issues.extend(f"{index_path}: {message}" for message in provenance)

    if library_abs:
        existing_files = _library_files(library_abs)
        current_book_dir = os.path.basename(os.path.normpath(base_abs))
        for original, card in zip(input_cards, canonical_cards):
            legacy_paths = existing_files.get(original.name, [])
            if (
                card.scope == "book"
                and original.name != card.name
                and any(_inside(os.path.join(library_abs, current_book_dir), path) for path in legacy_paths)
            ):
                migrations.append(
                    f"现有旧锚点 [[{original.name}]] 建议迁移到 [[{card.name}]]；未自动改名"
                )
        if migrations and not allow_legacy_anchors:
            problems.extend(
                f"{message}。请先执行迁移清单，或显式设置 allow_legacy_anchors=True"
                for message in migrations
            )
        resolvable = set(existing_files) | {card.name for card in canonical_cards} | {index_name} | known
    else:
        resolvable = {card.name for card in canonical_cards} | {index_name} | known

    unresolved: dict[str, int] = {}
    markdown_issues = []
    texts = [(path, text) for path, text, _card in todo] + [(index_path, final_index_body)]
    for path, text in texts:
        for token in iter_wikilinks(text):
            if token.alias_escaped and not token.in_table:
                markdown_issues.append(
                    f"{path}:{token.line} 普通正文应写 [[目标|显示名]]，不要写转义竖线"
                )
            elif token.display is not None and token.in_table and not token.alias_escaped:
                markdown_issues.append(
                    f"{path}:{token.line} 表格内别名应写 [[目标\\|显示名]]，否则竖线会拆列"
                )
            if token.target not in resolvable:
                unresolved[token.target] = unresolved.get(token.target, 0) + 1
    for target in sorted(unresolved):
        message = f"双链目标在库内不存在：[[{target}]]（{unresolved[target]} 处）"
        if target == "双链":
            message += "；说明性文字请写 `双链`"
        warnings.append(message)

    duplicates = []
    if library_abs:
        existing_files = _library_files(library_abs)
        for card in canonical_cards:
            paths = existing_files.get(card.name, [])
            expected = os.path.abspath(
                os.path.join(
                    os.path.join(library_abs, "概念卡") if card.scope == "global"
                    else os.path.join(library_abs, os.path.basename(os.path.normpath(base_abs))),
                    (
                        card.folder[len("概念卡/"):]
                        if card.scope == "global" and card.folder.startswith("概念卡/")
                        else ("" if card.scope == "global" and card.folder == "概念卡" else card.folder)
                    ),
                    f"{card.name}.md",
                )
            )
            others = [path for path in paths if os.path.abspath(path) != expected]
            if others:
                duplicates.append(
                    f"同名笔记：'{card.name}' 还存在于 {', '.join(others)}"
                )
    warnings.extend(duplicates)
    warnings.extend(migrations)
    warnings.extend(markdown_issues)

    if problems or schema_errors:
        details = problems + schema_errors
        raise ValueError("生成前校验未通过：\n- " + "\n- ".join(details))
    strict_issues = warnings + schema_warnings + provenance_issues
    if strict and strict_issues:
        raise ValueError("严格模式下的校验问题：\n- " + "\n- ".join(strict_issues))

    planned = [(path, text) for path, text, _card in todo] + [(index_path, final_index_body)]
    skipped = []
    to_write = []
    for path, text in planned:
        is_index = os.path.abspath(path) == os.path.abspath(index_path)
        if not overwrite and os.path.exists(path) and not is_index:
            skipped.append(path)
        elif is_index and os.path.exists(path) and index_mode == "merge":
            with open(path, encoding="utf-8") as handle:
                unchanged = handle.read() == text
            if unchanged:
                skipped.append(path)
            else:
                to_write.append((path, text))
        else:
            to_write.append((path, text))

    if dry_run:
        print(f"[dry-run] 将生成 vault：{base_abs}")
        for path, text in planned:
            state = "跳过" if path in skipped else "写入"
            print(f"  [{state}] {path} ({len(text)} 字符)")
        _print_warnings(warnings + schema_warnings + provenance_issues)
        return BuildReport(
            base_abs,
            index_path=index_path,
            unresolved_links=sorted(unresolved),
            duplicates=duplicates,
            warnings=warnings,
            schema_warnings=schema_warnings,
            provenance_issues=provenance_issues,
            migrations=migrations,
        )

    atomic_write_many(to_write)
    written = [path for path, _text in to_write]
    print(f"《{book_title}》vault 已生成：{base_abs}")
    print(f"  写入 {len(written)} 个文件，保留 {len(skipped)} 个已有文件")
    print(f"  总索引: {index_name}.md")
    _print_warnings(warnings + schema_warnings + provenance_issues)
    return BuildReport(
        base_abs,
        written=written,
        skipped=skipped,
        index_path=index_path,
        unresolved_links=sorted(unresolved),
        duplicates=duplicates,
        warnings=warnings,
        schema_warnings=schema_warnings,
        provenance_issues=provenance_issues,
        migrations=migrations,
    )
