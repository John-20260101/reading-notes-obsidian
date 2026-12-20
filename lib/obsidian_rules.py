# -*- coding: utf-8 -*-
"""Shared Obsidian naming, Markdown-link and frontmatter rules."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Iterable

__all__ = [
    "LinkToken",
    "UNSAFE_NAME_CHARS",
    "canonical_book_name",
    "format_wikilink",
    "iter_wikilinks",
    "parse_frontmatter",
    "rewrite_wikilink_targets",
    "sanitize_component",
    "validate_folder",
    "validate_frontmatter",
    "validate_name",
]

UNSAFE_NAME_CHARS = set('/\\|[]#^:*?"<>')
_WIKILINK_RE = re.compile(r"(!?)\[\[([^\]\n]+?)\]\]")
_FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")
_TABLE_DELIMITER_RE = re.compile(
    r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*$"
)

_GENERAL_KEYS = {
    "类型", "书", "tags", "aliases", "章号", "篇号", "卷", "篇", "出处", "主题",
    "模型", "场景", "指标类型", "目标值", "单位", "来源", "时效", "身份", "阵营",
    "回目", "概念", "原文标题", "原文定位", "核验日期", "核验状态",
}
_PLACEHOLDERS = ("待核实", "以官方原文为准")


@dataclass(frozen=True)
class LinkToken:
    start: int
    end: int
    inner: str
    target: str
    display: str | None
    line: int
    in_table: bool
    is_embed: bool
    alias_escaped: bool
    target_start: int
    target_end: int


def sanitize_component(value: str) -> str:
    """Return one safe filesystem/wiki-link component."""
    text = re.sub(r"[\s]+", " ", str(value)).strip().strip(".")
    for ch in sorted(UNSAFE_NAME_CHARS, key=lambda c: ord(c)):
        text = text.replace(ch, "-")
    text = re.sub(r"-{2,}", "-", text).strip(" -")
    return text or "未命名"


def canonical_book_name(book_title: str, label: str) -> str:
    """Return a stable book-scoped anchor such as 道德经·第01章."""
    book = sanitize_component(book_title)
    leaf = str(label).strip()
    prefix = f"{book}·"
    return leaf if leaf.startswith(prefix) else prefix + leaf


def validate_name(name: str) -> str | None:
    if not name or not str(name).strip():
        return "名称不能为空"
    if str(name) != str(name).strip():
        return f"名称首尾不能有空白：{name!r}"
    bad = sorted(set(str(name)) & UNSAFE_NAME_CHARS)
    if bad:
        return f"名称含非法字符 {''.join(bad)!r}：{name!r}"
    if str(name) in {".", ".."}:
        return f"名称不能是 {name!r}"
    return None


def validate_folder(folder: str) -> str | None:
    if not folder:
        return None
    if str(folder) != str(folder).strip():
        return f"folder 首尾不能有空白：{folder!r}"
    if os.path.isabs(folder):
        return f"folder 不能用绝对路径：{folder!r}"
    if "\\" in folder:
        return f"folder 不能含反斜杠：{folder!r}"
    for part in folder.split("/"):
        if not part or part in {".", ".."}:
            return f"folder 含非法路径段：{folder!r}"
        err = validate_name(part)
        if err:
            return f"folder 路径段非法：{err}"
    return None


def format_wikilink(target: str, display: str | None = None,
                    *, in_table: bool = False) -> str:
    """Format a real wiki-link, escaping the alias pipe only inside tables."""
    if not display:
        return f"[[{target}]]"
    separator = r"\|" if in_table else "|"
    return f"[[{target}{separator}{display}]]"


def _inline_code_ranges(line: str) -> list[tuple[int, int]]:
    ranges = []
    i = 0
    while i < len(line):
        if line[i] != "`":
            i += 1
            continue
        n = 1
        while i + n < len(line) and line[i + n] == "`":
            n += 1
        run = "`" * n
        end = line.find(run, i + n)
        while end >= 0 and (
            (end > 0 and line[end - 1] == "`")
            or (end + n < len(line) and line[end + n] == "`")
        ):
            end = line.find(run, end + n)
        if end < 0:
            i += n
            continue
        ranges.append((i, end + n))
        i = end + n
    return ranges


def _context_lines(lines: list[str]) -> tuple[set[int], set[int]]:
    fenced: set[int] = set()
    table: set[int] = set()
    fence_char = ""
    fence_len = 0
    for idx, line in enumerate(lines, 1):
        match = _FENCE_RE.match(line)
        if fence_char:
            fenced.add(idx)
            if match and match.group(1)[0] == fence_char and len(match.group(1)) >= fence_len:
                fence_char = ""
                fence_len = 0
            continue
        if match:
            fence_char = match.group(1)[0]
            fence_len = len(match.group(1))
            fenced.add(idx)

    for idx, line in enumerate(lines):
        if idx + 1 in fenced or not _TABLE_DELIMITER_RE.match(line):
            continue
        if "|" not in line:
            continue
        table.add(idx)
        if idx - 1 >= 0:
            table.add(idx - 1)
        j = idx + 1
        while j < len(lines) and lines[j].strip() and "|" in lines[j]:
            if j + 1 not in fenced:
                table.add(j)
            j += 1
    return fenced, table


def iter_wikilinks(text: str) -> Iterable[LinkToken]:
    """Yield links that Obsidian renders, excluding fenced/inline code."""
    lines = text.splitlines(keepends=True)
    plain = [ln.rstrip("\r\n") for ln in lines]
    fenced, table = _context_lines(plain)
    offsets = []
    offset = 0
    for line in lines:
        offsets.append(offset)
        offset += len(line)

    for line_no, line in enumerate(plain, 1):
        if line_no in fenced:
            continue
        code_ranges = _inline_code_ranges(line)
        for match in _WIKILINK_RE.finditer(line):
            if any(start <= match.start() < end for start, end in code_ranges):
                continue
            inner = match.group(2)
            pipe = inner.find("|")
            escaped = pipe > 0 and inner[pipe - 1] == "\\"
            target_raw = inner[:pipe - 1] if escaped else (inner[:pipe] if pipe >= 0 else inner)
            display = inner[pipe + 1:] if pipe >= 0 else None
            target_leaf = target_raw.split("#", 1)[0].strip()
            if not target_leaf:
                continue
            leading = len(target_raw) - len(target_raw.lstrip())
            target_start = offsets[line_no - 1] + match.start(2) + leading
            target_end = target_start + len(target_leaf)
            yield LinkToken(
                start=offsets[line_no - 1] + match.start(),
                end=offsets[line_no - 1] + match.end(),
                inner=inner,
                target=target_leaf,
                display=display,
                line=line_no,
                in_table=(line_no - 1) in table,
                is_embed=bool(match.group(1)),
                alias_escaped=escaped,
                target_start=target_start,
                target_end=target_end,
            )


def rewrite_wikilink_targets(text: str, mapping: dict[str, str]) -> str:
    """Rewrite targets without changing aliases, headings or table escaping."""
    if not mapping:
        return text
    changes = []
    for token in iter_wikilinks(text):
        replacement = mapping.get(token.target)
        if replacement and replacement != token.target:
            changes.append((token.target_start, token.target_end, replacement))
    for start, end, replacement in reversed(changes):
        text = text[:start] + replacement + text[end:]
    return text


def _fallback_yaml(body: str):
    data = {}
    current = None
    for raw in body.splitlines():
        line = raw.rstrip()
        if not line or line.lstrip().startswith("#"):
            continue
        if line.startswith(("  - ", "- ")) and current:
            data.setdefault(current, [])
            if not isinstance(data[current], list):
                return None, "列表字段混用标量"
            data[current].append(line.split("-", 1)[1].strip().strip("\"'"))
            continue
        if ":" not in line or line.startswith(" "):
            return None, "无法解析的 YAML 行"
        key, value = line.split(":", 1)
        key, value = key.strip(), value.strip()
        current = key
        if value == "[]":
            data[key] = []
        elif value:
            if value[:1] in {"'", '"'} and value[-1:] == value[:1]:
                value = value[1:-1]
            data[key] = value
        else:
            data[key] = []
    return data, None


def parse_frontmatter(text: str):
    """Return (has_frontmatter, mapping, error)."""
    if not text.startswith("---\n") and not text.startswith("---\r\n"):
        return False, {}, None
    end = re.search(r"\r?\n---(?=\r?\n|$)", text[4:])
    if not end:
        return True, {}, "缺少结束的 ---"
    body = text[4:4 + end.start()]
    try:
        import yaml
    except ImportError:
        data, err = _fallback_yaml(body)
        return True, data or {}, err
    try:
        data = yaml.safe_load(body) or {}
    except Exception as exc:  # noqa: BLE001
        return True, {}, str(exc).splitlines()[0]
    if not isinstance(data, dict):
        return True, {}, "frontmatter 顶层必须是映射"
    return True, data, None


def _type_name(data: dict) -> str:
    return str(data.get("类型", "")).split("（", 1)[0].strip()


def validate_frontmatter(
    data: dict, *, kind: str = "card"
) -> tuple[list[str], list[str], list[str]]:
    """Validate required keys and return (errors, warnings, provenance review)."""
    errors: list[str] = []
    warnings: list[str] = []
    review: list[str] = []
    if not isinstance(data, dict):
        return ["frontmatter 不是映射"], [], []
    card_type = _type_name(data)
    if not card_type:
        errors.append("缺少必填字段：类型")
    if not str(data.get("书", "")).strip():
        errors.append("缺少必填字段：书")
    for key in ("tags", "aliases"):
        if key in data and not isinstance(data[key], list):
            errors.append(f"{key} 必须是列表")
    unknown = sorted(set(data) - _GENERAL_KEYS)
    for key in unknown:
        warnings.append(f"frontmatter 使用未登记键：{key}")

    if kind == "index":
        if card_type and "索引" not in card_type and "总书库" not in card_type and "总览" not in card_type:
            errors.append(f"索引页类型不合适：{card_type}")
        return errors, warnings, review

    if "章节卡" in card_type:
        modes = [key for key in ("章号", "篇号") if key in data]
        if not modes:
            errors.append("章节卡必须提供 章号 或 篇号")
        if len(modes) > 1:
            errors.append("章节卡不能同时使用 章号 和 篇号")
    if any(word in card_type for word in ("金句卡", "RIA")):
        if not str(data.get("出处", "")).strip():
            errors.append("RIA 金句卡缺少必填字段：出处")
    if "人物卡" in card_type:
        for key in ("出处", "身份"):
            if not str(data.get(key, "")).strip():
                errors.append(f"人物卡缺少必填字段：{key}")
    if "指标卡" in card_type or "主要指标" in card_type:
        required = ("指标类型", "目标值", "来源", "原文标题", "原文定位",
                    "核验日期", "核验状态")
        for key in required:
            if not str(data.get(key, "")).strip():
                errors.append(f"政策指标卡缺少可核对来源字段：{key}")
        status = str(data.get("核验状态", "")).strip()
        if status and status not in {"已核验", "待人工核验", "待核实"}:
            errors.append("核验状态只能是：已核验 / 待人工核验 / 待核实")
        serialized = "\n".join(str(v) for v in data.values())
        if status == "已核验" and any(mark in serialized for mark in _PLACEHOLDERS):
            errors.append("核验状态为已核验，但字段仍含待核实占位符")
        if status != "已核验":
            review.append(f"政策指标卡尚未完成核验：{status or '未标注'}")
    return errors, warnings, review
