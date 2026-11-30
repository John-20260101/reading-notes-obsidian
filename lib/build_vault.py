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
             nav=["第02章"],
             tags=["道法自然"]),
    ]

    build_vault(
        base_dir="/path/to/vault/道德经",
        book_title="道德经",
        index_name="道德经·总索引",
        cards=cards,
        index_intro="《道德经》｜老子 ｜ 81章 + 6概念卡",
        index_sections=[("📖 章节卡", [...]), ...],
        cross_links=["与《纳瓦尔宝典》...：[[减少自我]] ↔ [[第08章]]"],
        source_note="原文采用通行王弼本，学术引用请以权威校订本为准。",
    )

build_vault() 的常用可选参数：
    dry_run=True          只打印将写入的文件清单，不落盘
    overwrite=False       已存在的卡片不覆盖，并统计跳过数量
    check_duplicates=True 默认开启；本次生成内卡片名重复时抛 ValueError
    library_dir=...       给出「读书笔记」库根目录时，会检测跨书同名卡、校验跨书双链
    known_titles=[...]    额外的合法双链目标（如别的书的总索引名）
    strict=True           把下列「警告」升级为 ValueError（链接悬空、跨书重名）
    index_mode="merge"    总索引合并写入，保留已有的「跨书联结」与手工小节
    tags_in_frontmatter=True  tags 落进 YAML（Dataview / 属性面板可见），默认开
    tags_in_body=False        是否额外在卡片底部渲染 #标签 行（默认关，避免与属性重复）

build_vault() 返回 BuildReport（str 的子类，str 值即 base_dir，因此旧脚本
`base_dir = build_vault(...)` 的写法依然成立），额外带 .written / .skipped /
.unresolved_links / .duplicates / .warnings，可直接用于生成后的自检与汇报。

一切基于不可变数据：Card 是只读的数据类，函数返回新字符串而不修改入参。
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Iterable, Optional, Sequence

__all__ = [
    "Card",
    "BuildReport",
    "build_vault",
    "build_index",
    "render_card",
    "render_links",
    "scan_library",
]

# [[目标]] / [[目标|别名]] / [[目标#小节]] 都要能取到「目标」本身
_WIKILINK_RE = re.compile(r"\[\[([^\]\n|#]+)")
# Obsidian 文件名与 Markdown 双链语法的共同禁用字符
_UNSAFE_NAME_CHARS = set('/\\|[]#^:*?"<>')


# ----------------------------- 数据模型 -----------------------------

@dataclass(frozen=True)
class Card:
    """一张卡片的完整描述。frozen=True 保证不可变，避免隐藏副作用。"""
    folder: str = ""                         # 所属子文件夹（如 "章节卡"）；"" 表示 vault 根
    name: str = ""                           # 卡片文件名（不含 .md），也是双链锚点
    sections: tuple = ()                     # [(标题, 正文), ...] 有序小节
    frontmatter: Optional[dict] = None       # YAML frontmatter 键值
    links: Optional[dict] = None             # {"关联概念": ["A", "B"]} → 渲染为双链小节
    nav: tuple = ()                          # 顶部导航双链锚点列表
    tags: tuple = ()                         # 标签（不含 #）
    aliases: tuple = ()                      # Obsidian 别名，落到 frontmatter aliases

    def __post_init__(self):
        # 允许调用方传 list，内部转 tuple 以维持不可变
        object.__setattr__(self, "sections", tuple(self.sections))
        object.__setattr__(self, "nav", tuple(self.nav))
        object.__setattr__(self, "tags", tuple(self.tags))
        object.__setattr__(self, "aliases", tuple(self.aliases))


class BuildReport(str):
    """
    生成结果。是 str 的子类，字符串值等于 base_dir —— 让 `d = build_vault(...)`
    这类旧写法继续可用（d 能直接喂给 os.path.join），同时可读结构化字段。
    """

    def __new__(cls, base_dir, written=None, skipped=None, index_path=None,
                unresolved_links=None, duplicates=None, warnings=None):
        obj = super().__new__(cls, base_dir)
        obj.base_dir = base_dir
        obj.written = list(written or [])
        obj.skipped = list(skipped or [])
        obj.index_path = index_path
        obj.unresolved_links = list(unresolved_links or [])
        obj.duplicates = list(duplicates or [])
        obj.warnings = list(warnings or [])
        return obj

    @property
    def ok(self) -> bool:
        """没有任何警告时视为干净生成。"""
        return not (self.unresolved_links or self.duplicates or self.warnings)


# ----------------------------- YAML 渲染 -----------------------------

# 会被 YAML 解析成非字符串的裸词
_YAML_RESERVED = {"null", "~", "true", "false", "yes", "no", "on", "off", "y", "n"}
# 出现在首字符时就必须加引号的 YAML 指示符
_INDICATOR_START = set("&*!|>'\"%@`,]}#")
_NUMERIC_RE = re.compile(
    r"^[-+]?(?:\d[\d_]*)(?:\.\d+)?$"      # 2024 / 1.5 / -3
    r"|^[-+]?\.\d+$"                       # .5
    r"|^0x[0-9a-fA-F]+$|^0o[0-7]+$"        # 十六/八进制
)
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")
_TIME_RE = re.compile(r"^\d[\d._]*:\d")   # 12:30 / 1:2:3（YAML 1.1 六进制陷阱）


def _needs_quote(s: str) -> bool:
    """判断标量是否必须加引号，否则 YAML 会截断/改写/报错。"""
    if s == "":
        return True
    if s != s.strip():                       # 前后空白
        return True
    if "\n" in s or "\r" in s or "\t" in s:  # 多行或制表符
        return True
    low = s.lower()
    if low in _YAML_RESERVED:
        return True
    if s[0] in _INDICATOR_START:
        return True
    if s[0] in "-?:" and (len(s) == 1 or s[1].isspace()):
        return True
    if " #" in s or s.startswith("#"):       # 「 #」之后会被当注释丢掉
        return True
    if ": " in s or s.endswith(":"):
        return True
    if _NUMERIC_RE.match(s) or _DATE_RE.match(s) or _TIME_RE.match(s):
        return True
    return False


def _quote(s: str) -> str:
    out = (s.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\n", "\\n")
            .replace("\r", "\\r")
            .replace("\t", "\\t"))
    return f'"{out}"'


def _yaml_scalar(v) -> str:
    """把单个值渲染为安全的 YAML 标量（字符串绝不静默失真）。"""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return repr(v) if isinstance(v, float) else str(v)
    if v is None:
        return "null"
    s = str(v)
    return _quote(s) if _needs_quote(s) else s


def _render_frontmatter(fm: Optional[dict]) -> str:
    """块状 YAML：列表用 `- item` 缩进写法，Obsidian 属性面板编辑体验最好。"""
    if not fm:
        return ""
    lines = ["---"]
    for k, v in fm.items():
        key = _yaml_scalar(k) if _needs_quote(str(k)) else str(k)
        if isinstance(v, (list, tuple)):
            items = [x for x in v if x not in (None, "")]
            if not items:
                lines.append(f"{key}: []")
            else:
                lines.append(f"{key}:")
                for item in items:
                    lines.append(f"  - {_yaml_scalar(item)}")
        else:
            lines.append(f"{key}: {_yaml_scalar(v)}")
    lines.append("---\n")
    return "\n".join(lines)


# ----------------------------- 渲染 -----------------------------

def render_links(names) -> str:
    """把名称列表渲染为顿号分隔的 Obsidian 双链；空列表返回 （无）。"""
    if isinstance(names, str):
        names = [names]
    names = [n for n in (names or []) if n]
    return "、".join(f"[[{n}]]" for n in names) if names else "（无）"


def _merge_list_field(fm: dict, key: str, extra) -> None:
    """
    把 Card 上的 tags/aliases 并入 frontmatter 的同名键。

    早先的实现是「frontmatter 已有该键就整条丢弃 Card 上的值」——那是静默丢数据：
    调用方写了 tags=["a"]，结果卡上只剩 frontmatter 里的 tags=["b"]。
    现在改为并集，保持原有顺序在前。
    """
    if not extra:
        return
    existing = fm.get(key)
    if existing is None or existing == "":
        fm[key] = list(extra)
        return
    if isinstance(existing, str):
        existing = [existing]
    if not isinstance(existing, (list, tuple)):
        return                      # 结构太奇怪就保持原样，不擅自改写
    merged = list(existing)
    for item in extra:
        if item not in merged:
            merged.append(item)
    fm[key] = merged


def render_card(card: Card, index_name: str,
                tags_in_frontmatter: bool = True, tags_in_body: bool = False) -> str:
    """把一张 Card 渲染成完整 markdown 文本（纯函数，不落盘）。"""
    fm = dict(card.frontmatter or {})
    if tags_in_frontmatter:
        _merge_list_field(fm, "tags", list(card.tags))
    _merge_list_field(fm, "aliases", list(card.aliases))

    parts = []
    rendered_fm = _render_frontmatter(fm)
    if rendered_fm:
        parts.append(rendered_fm)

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

    if tags_in_body and card.tags:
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
        # 说明性散文里的「双链」二字必须加反引号，否则会变成指向库根同名笔记的幻影节点
        lines.append("> 提示：多本书同处一个 Obsidian 库时，跨书双链可直接跳转，"
                     "关系图谱会显示书与书之间的思想连接。")

    return "\n".join(lines).rstrip() + "\n"


# ----------------------------- 校验与扫描 -----------------------------

def _check_name(card: Card, problems: list) -> None:
    where = f"{card.folder}/{card.name}" if card.folder else card.name
    if not card.name or not card.name.strip():
        problems.append(f"卡片缺 name：folder={card.folder!r}")
        return
    if card.name != card.name.strip():
        problems.append(f"卡名首尾有空白，会产生无法点击的双链：{where!r}")
    bad = sorted(set(card.name) & _UNSAFE_NAME_CHARS)
    if bad:
        problems.append(
            f"卡名含双链/文件名非法字符 {''.join(bad)!r}：{where!r}"
            f"（文件名即双链锚点，这些字符会被 Obsidian 误解析）"
        )
    if card.folder:
        if card.folder != card.folder.strip():
            problems.append(f"folder 首尾有空白：{card.folder!r}")
        if os.path.isabs(card.folder):
            problems.append(f"folder 不能用绝对路径：{card.folder!r}")
        if ".." in card.folder.split(os.sep):
            problems.append(f"folder 不能用 .. 跳出 vault：{card.folder!r}")


def scan_library(root: str) -> dict:
    """
    扫描一个「读书笔记」库，返回 {笔记名: {所属书目录, ...}}。
    同名笔记会被多条书目录共享 —— 这正是跨书双链歧义的来源。
    """
    stems: dict = {}
    root = os.path.expanduser(root)
    for dirpath, _dirnames, filenames in os.walk(root):
        for fn in filenames:
            if not fn.endswith(".md"):
                continue
            rel = os.path.relpath(dirpath, root)
            book = rel.split(os.sep)[0] if rel and rel != "." else ""
            stems.setdefault(fn[:-3], set()).add(book)
    return stems


def _collect_targets(cards, index_sections, cross_links) -> list:
    """收集本次生成会写进 vault 的所有双链目标。"""
    targets = []
    for card in cards:
        for label, names in (card.links or {}).items():
            if isinstance(names, str):
                names = [names]
            targets.extend(n for n in names if n)
        targets.extend(a for a in card.nav if a)
    for _title, rows in index_sections or []:
        for row in rows:
            targets.extend(m.strip() for m in _WIKILINK_RE.findall(row))
    for row in cross_links or []:
        targets.extend(m.strip() for m in _WIKILINK_RE.findall(row))
    return targets


# ----------------------------- 落盘入口 -----------------------------

def build_vault(base_dir, book_title, index_name, cards,
                index_intro, index_sections,
                cross_links=None, source_note=None, index_body=None,
                dry_run=False, overwrite=True, check_duplicates=True,
                *, library_dir=None, known_titles=None, strict=False,
                index_mode="overwrite", tags_in_frontmatter=True,
                tags_in_body=False):
    """
    生成整个 vault：创建目录、写每张卡片、写总索引，最后打印统计。

    dry_run=True 时只打印将写入的文件，不落盘。
    overwrite=False 时跳过已存在的卡片文件（总索引按 index_mode 处理）。
    check_duplicates=True 时，本次生成内卡片名重复会抛 ValueError（双链锚点必须唯一）。
    library_dir 给定时额外检测跨书同名卡，并用库内其它笔记解析跨书双链。
    strict=True 时把「链接悬空 / 跨书重名」从警告升级为 ValueError。

    返回 BuildReport（str 子类，值等于 base_dir）。
    """
    cards = list(cards or [])
    base_abs = os.path.abspath(os.path.expanduser(str(base_dir)))
    book_dir = os.path.basename(os.path.normpath(base_abs))

    problems: list = []
    warnings: list = []

    # ---- 1) 卡名/目录合法性 + 越界防护 ----
    for card in cards:
        _check_name(card, problems)
        target_dir = os.path.join(base_abs, card.folder) if card.folder else base_abs
        target = os.path.abspath(os.path.join(target_dir, f"{card.name}.md"))
        try:
            inside = os.path.commonpath([base_abs, target]) == base_abs
        except ValueError:                     # 不同盘符/异常路径
            inside = False
        if not inside:
            problems.append(f"卡片路径逃出 vault 根目录：{target!r}（base={base_abs!r}）")

    # ---- 2) 本次生成内重名 + 索引名冲突 ----
    if check_duplicates:
        seen = {}
        for card in cards:
            key = card.name.strip()
            if key in seen:
                problems.append(
                    f"卡片名重复：'{key}' 已由文件夹 {seen[key]!r} 使用，"
                    f"无法与文件夹 {card.folder!r} 并存（双链锚点必须唯一）"
                )
            seen.setdefault(key, card.folder)

    # 总索引文件名若与某张卡同名，落盘时索引会覆盖那张卡（静默丢内容）
    if index_name:
        for card in cards:
            if card.name.strip() == index_name.strip():
                problems.append(
                    f"总索引名 '{index_name}' 与卡片 '{card.name}' 同名，"
                    f"生成时索引会覆盖该卡片。请给总索引换个名字（如 '{book_title}·总索引'）。"
                )
                break

    if problems:
        raise ValueError("生成前的校验未通过：\n- " + "\n- ".join(problems))

    # ---- 3) 统计 ----
    counts = {}
    for card in cards:
        counts[card.folder or "（根目录）"] = counts.get(card.folder or "（根目录）", 0) + 1

    todo = []
    for card in cards:
        target_dir = os.path.join(base_abs, card.folder) if card.folder else base_abs
        text = render_card(card, index_name,
                           tags_in_frontmatter=tags_in_frontmatter,
                           tags_in_body=tags_in_body)
        todo.append((target_dir, f"{card.name}.md", text))

    if index_body is None:
        index_body = build_index(index_name, index_intro, index_sections,
                                 cross_links, source_note)
    index_path = os.path.join(base_abs, f"{index_name}.md")

    # ---- 4) 双链完整性 + 跨书重名 ----
    lib_stems = scan_library(library_dir) if library_dir else {}
    resolvable = {c.name for c in cards} | set(index_name and {index_name} or set())
    resolvable |= set(known_titles or ())
    if lib_stems:
        resolvable |= set(lib_stems)

    unresolved = {}
    for target in _collect_targets(cards, index_sections, cross_links):
        if target and target not in resolvable:
            unresolved[target] = unresolved.get(target, 0) + 1
    for target in sorted(unresolved):
        msg = f"双链目标在库内不存在：[[{target}]]（{unresolved[target]} 处）"
        if target == "双链":
            msg += " —— 说明性文字请写成 `双链`（反引号），否则会生成幻影节点"
        warnings.append(msg)

    duplicates = []
    if lib_stems:
        for name in sorted({c.name for c in cards}):
            where = lib_stems.get(name)
            if not where:
                continue
            others = sorted(b for b in where if b and b != book_dir)
            if others:
                duplicates.append(f"跨书同名卡：'{name}' 也存在于 {others}（双链会歧义，建议限定名或用 aliases）")
    warnings.extend(duplicates)

    if strict and warnings:
        raise ValueError("严格模式下的校验问题：\n- " + "\n- ".join(warnings))

    # ---- 5) 落盘 ----
    skipped = []
    existing_index = None
    if os.path.exists(index_path):
        try:
            with open(index_path, encoding="utf-8") as fh:
                existing_index = fh.read()
        except OSError:
            existing_index = None

    if index_mode == "merge" and existing_index:
        for marker in ("## 🌏 跨书联结", "## 📝 手工笔记"):
            if marker in existing_index and marker not in index_body:
                block = _extract_section(existing_index, marker)
                if block:
                    index_body = index_body.rstrip() + "\n\n" + block.rstrip() + "\n"
    elif index_mode == "append" and existing_index and index_body not in existing_index:
        index_body = existing_index.rstrip() + "\n\n" + index_body

    if dry_run:
        print(f"[dry-run] 将生成 vault：{base_abs}")
        for _dir, fname, text in todo:
            print(f"  {os.path.join(_dir, fname)}  ({len(text)} 字符)")
        print(f"  {index_path}  ({len(index_body)} 字符)")
        if warnings:
            _print_warnings(warnings)
        return BuildReport(base_abs, written=[], skipped=[], index_path=index_path,
                           unresolved_links=sorted(unresolved), duplicates=duplicates,
                           warnings=warnings)

    os.makedirs(base_abs, exist_ok=True)
    for f in sorted({c.folder for c in cards if c.folder}):
        os.makedirs(os.path.join(base_abs, f), exist_ok=True)

    written = []
    for _dir, fname, text in todo:
        path = os.path.join(_dir, fname)
        if not overwrite and os.path.exists(path):
            skipped.append(path)
            print(f"  ⏭️ 跳过已存在：{path}")
            continue
        os.makedirs(_dir, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        written.append(path)

    with open(index_path, "w", encoding="utf-8") as fh:
        fh.write(index_body)
    written.append(index_path)

    # ---- 6) 统计输出 ----
    print(f"《{book_title}》vault 已生成：{base_abs}")
    for folder, n in sorted(counts.items()):
        print(f"  {folder}: {n} 张卡片")
    print(f"  总索引: {index_name}.md")
    print(f"  合计 {len(written)} 个文件")
    if skipped:
        print(f"  跳过 {len(skipped)} 个已存在文件（overwrite=False）")
    if warnings:
        _print_warnings(warnings)

    return BuildReport(base_abs, written=written, skipped=skipped, index_path=index_path,
                       unresolved_links=sorted(unresolved), duplicates=duplicates,
                       warnings=warnings)


def _extract_section(text: str, marker: str) -> str:
    """从已有 markdown 中取出一个 `## xxx` 小节（含标题行）。"""
    lines = text.splitlines()
    try:
        start = next(i for i, ln in enumerate(lines) if ln.strip() == marker)
    except StopIteration:
        return ""
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i].startswith("## "):
            end = i
            break
    return "\n".join(lines[start:end]).strip()


def _print_warnings(warnings: Iterable, limit: int = 10) -> None:
    warnings = list(warnings)
    print(f"  ⚠️ 自检发现 {len(warnings)} 项问题：")
    for w in warnings[:limit]:
        print(f"    - {w}")
    if len(warnings) > limit:
        print(f"    …… 其余 {len(warnings) - limit} 项见返回值的 .warnings")
