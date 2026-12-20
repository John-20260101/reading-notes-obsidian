# -*- coding: utf-8 -*-
"""Deterministic regression suite for reading-notes-obsidian."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(SKILL, "lib"))

import build_vault as build_module  # noqa: E402
from build_vault import (  # noqa: E402
    Card,
    atomic_write_many,
    build_vault,
    render_card,
    resolve_output_dir,
    _yaml_scalar,
)
from build_library_moc import build_library_moc  # noqa: E402
from link_audit import audit_library, fix_backticks, migration_plan  # noqa: E402

_passed = 0
_failed = 0
_verbose = "-v" in sys.argv


def check(name: str, condition: bool, detail: str = "") -> None:
    global _passed, _failed
    if condition:
        _passed += 1
        if _verbose:
            print(f"  PASS {name}")
    else:
        _failed += 1
        print(f"  FAIL {name}  {detail}")


def raises(fn, exc=ValueError) -> bool:
    try:
        fn()
    except exc:
        return True
    except Exception:  # noqa: BLE001
        return False
    return False


def card(name: str, **kwargs) -> Card:
    frontmatter = dict(kwargs.pop("frontmatter", {}))
    frontmatter.setdefault("类型", "概念卡")
    return Card(name=name, frontmatter=frontmatter, **kwargs)


def write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def yaml_parse(text: str) -> dict:
    body = text.split("---", 2)[1]
    try:
        import yaml
    except ImportError:
        return {}
    return yaml.safe_load(body) or {}


def t_yaml_scalars(tmp):
    values = [
        "核心 #1", "- 项目符号", "? 问号", "a: b", "2024", "1.5",
        "yes", "null", "~", " 前导空格", "#井号开头", "多行\n第二行",
        "12:30", "0x1f", "第01章",
    ]
    for value in values:
        rendered = _yaml_scalar(value)
        parsed = yaml_parse(f"---\nk: {rendered}\n---\n")
        if parsed:
            check(f"YAML round-trip {value!r}", parsed.get("k") == value)
        else:
            check(f"YAML safety {value!r}", "\n" not in rendered.replace("\\n", ""))


def t_path_safety(tmp):
    base = os.path.join(tmp, "vault")
    check("folder .. 被拦截", raises(lambda: build_vault(
        base, "t", "t·总索引", [card("c", folder="../../escaped")],
        "i", [("s", [])],
    )))
    for bad in ("a|b", "c[d]", "x#y", "e/f"):
        check(f"非法卡名 {bad!r}", raises(lambda b=bad: build_vault(
            os.path.join(tmp, "bad-" + str(abs(hash(b)))), "t", "t·总索引",
            [card(b)], "i", [("s", [])],
        )))
    check("索引名不能越界", raises(lambda: build_vault(
        os.path.join(tmp, "index-escape", "vault"), "t", "../../escaped",
        [card("c")], "i", [("s", [])],
    )))
    check("越界索引未落盘", not os.path.exists(os.path.join(tmp, "escaped.md")))
    check("索引名不能含斜杠", raises(lambda: build_vault(
        os.path.join(tmp, "index-slash"), "t", "sub/index",
        [card("c")], "i", [("s", [])],
    )))
    check("索引与卡片同名被拦截", raises(lambda: build_vault(
        os.path.join(tmp, "collision"), "t", "t·卡片", [card("卡片")],
        "i", [("s", [])],
    )))
    expanded = resolve_output_dir("书", environ={
        "READING_NOTES_OBSIDIAN_OUTPUT_DIR": os.path.join(tmp, "library")
    })
    check("环境变量按库根解释并追加书名", expanded.endswith("library/书"))
    explicit = resolve_output_dir(
        "书", requested=os.path.join(tmp, "explicit"),
        environ={"READING_NOTES_OBSIDIAN_OUTPUT_DIR": os.path.join(tmp, "ignored")},
    )
    check("用户明确路径优先于环境变量", explicit == os.path.join(tmp, "explicit"))


def t_links_and_schema(tmp):
    lib = os.path.join(tmp, "lib")
    old = os.path.join(lib, "旧书")
    write(os.path.join(old, "旧书·总索引.md"), "---\n类型: 总索引\n书: 旧书\n---\n# 旧书\n")
    # Exact canonical collision in another book.
    write(os.path.join(old, "新书·同名卡.md"), "---\n类型: 概念卡\n书: 旧书\n---\n# 卡\n")
    report = build_vault(
        os.path.join(lib, "新书"), "新书", "新书·总索引",
        [card(
            "同名卡",
            links={"关联": ["外部索引"]},
            sections=[("正文", "这里还有 [[正文断链]]")],
        )],
        "i", [("入口", ["- [[外部索引]]"])],
        library_dir=lib,
    )
    check("正文内悬空链接被报告", "正文断链" in report.unresolved_links, report.unresolved_links)
    check("结构化链接悬空被报告", "外部索引" in report.unresolved_links)
    check("跨书规范化锚点冲突被报告", any("新书·同名卡" in item for item in report.duplicates))
    check("有问题时 report.ok 为 False", report.ok is False)
    check("严格模式写前抛错", raises(lambda: build_vault(
        os.path.join(lib, "严格"), "严格", "严格·总索引",
        [card("卡", sections=[("正文", "[[缺失]]")])],
        "i", [("s", [])], strict=True,
    )))
    check("严格模式拒绝表格内未转义别名", raises(lambda: build_vault(
        os.path.join(lib, "表格严格"), "表格严格", "表格严格·总索引",
        [card("卡")], "i",
        [("表", ["| 项 |", "|---|", "| [[卡|显示]] |"])], strict=True,
    )))
    rendered = render_card(card(
        "卡A", tags=["t1"], aliases=["别名A"],
        frontmatter={"tags": ["原有"], "aliases": ["原别名"]},
    ), "索引", book_for_frontmatter="书")
    data = yaml_parse(rendered)
    check("tags 进入 frontmatter 并合并", data.get("tags") == ["原有", "t1"])
    check("aliases 进入 frontmatter 并合并", data.get("aliases") == ["原别名", "别名A"])
    check("自动写入书字段", data.get("书") == "书")


def t_unique_anchors_and_global(tmp):
    lib = os.path.join(tmp, "namespace")
    build_vault(
        os.path.join(lib, "道德经"), "道德经", "总索引",
        [Card(folder="章节卡", name="第01章",
              frontmatter={"类型": "章节卡", "章号": 1},
              sections=[("正文", "回到 [[第01章]]")])],
        "i", [("章", ["- [[第01章]]"])],
        library_dir=lib,
    )
    build_vault(
        os.path.join(lib, "论语"), "论语", "总索引",
        [Card(folder="章节卡", name="第01章",
              frontmatter={"类型": "章节卡", "章号": 1})],
        "i", [("章", ["- [[第01章]]"])],
        library_dir=lib,
    )
    first = os.path.join(lib, "道德经", "章节卡", "道德经·第01章.md")
    second = os.path.join(lib, "论语", "章节卡", "论语·第01章.md")
    check("第一本书生成书名命名空间", os.path.exists(first))
    check("正文内链接同步改为唯一锚点",
          "[[道德经·第01章]]" in open(first, encoding="utf-8").read())
    check("第二本书生成独立命名空间", os.path.exists(second))
    check("通用总索引名自动命名空间", os.path.exists(os.path.join(lib, "道德经", "道德经·总索引.md")))

    for book in ("系统之美", "复杂"):
        build_vault(
            os.path.join(lib, book), book, f"{book}·总索引",
            [Card(folder="概念卡", name="韧性", scope="global",
                  frontmatter={"类型": "概念卡"}, sections=[("一句话", "恢复力")])],
            "i", [("概念", ["- [[韧性]]"])],
            library_dir=lib,
        )
    globals_ = os.path.join(lib, "概念卡", "韧性.md")
    check("全局概念只落一张卡", os.path.exists(globals_))
    check("全局概念位于库级目录", os.path.isfile(globals_))


def t_write_protection_and_atomic(tmp):
    vault = os.path.join(tmp, "write")
    build_vault(vault, "书", "书·总索引", [card("卡A", sections=[("x", "原生成")])],
                "i", [("s", [])])
    card_path = os.path.join(vault, "书·卡A.md")
    write(card_path, open(card_path, encoding="utf-8").read() + "\n人工补充\n")
    index_path = os.path.join(vault, "书·总索引.md")
    old = open(index_path, encoding="utf-8").read()
    old = old.replace(
        "## 📝 手工笔记\n",
        "## 📝 手工笔记\n\n- 我手写的计划\n",
    )
    old += "\n## 🌏 跨书联结\n\n- 旧连接：[[旧目标]]\n"
    write(index_path, old)

    build_vault(
        vault, "书", "书·总索引", [card("卡A", sections=[("x", "新生成")])],
        "new", [("s", [])], cross_links=["- 新连接：[[书·卡A]]"],
        index_mode="merge",
    )
    check("默认不覆盖已有卡片", "人工补充" in open(card_path, encoding="utf-8").read())
    merged = open(index_path, encoding="utf-8").read()
    check("默认 merge 保留手工笔记", "我手写的计划" in merged)
    check("merge 保留旧跨书联结", "旧连接" in merged)
    check("merge 写入新跨书联结", "新连接" in merged)
    check("生成区与手工区有独立标记",
          "reading-notes:generated:start" in merged and "reading-notes:manual:start" in merged)

    before = open(card_path, encoding="utf-8").read()
    build_vault(
        vault, "书", "书·总索引", [card("卡A", sections=[("x", "显式覆盖")])],
        "overwrite", [("s", [])], overwrite=True, index_mode="overwrite",
    )
    check("显式 overwrite 才替换卡片", open(card_path, encoding="utf-8").read() != before)
    check("显式 overwrite 才替换索引", "我手写的计划" not in open(index_path, encoding="utf-8").read())

    dry = os.path.join(tmp, "dry")
    build_vault(dry, "书", "书·总索引", [card("卡")], "i", [("s", [])], dry_run=True)
    check("dry_run 不创建文件", not os.path.exists(os.path.join(dry, "书·卡.md")))

    original = os.replace
    calls = {"n": 0}
    def flaky_replace(src, dst):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("injected replace failure")
        return original(src, dst)

    one = os.path.join(tmp, "atomic-1.md")
    two = os.path.join(tmp, "atomic-2.md")
    write(one, "old-1")
    write(two, "old-2")
    os.replace = flaky_replace
    try:
        failed = raises(lambda: atomic_write_many([(one, "new-1"), (two, "new-2")]), OSError)
    finally:
        os.replace = original
    check("原子写入中途失败会抛错", failed)
    check("失败后第一个文件已回滚", open(one, encoding="utf-8").read() == "old-1")
    check("失败后第二个文件保持原样", open(two, encoding="utf-8").read() == "old-2")


def t_legacy_migration(tmp):
    root = os.path.join(tmp, "legacy")
    book = os.path.join(root, "旧书")
    write(os.path.join(book, "旧书·总索引.md"), "---\n类型: 总索引\n书: 旧书\n---\n# 索引\n")
    write(os.path.join(book, "第01章.md"), "---\n类型: 章节卡\n书: 旧书\n章号: 1\n---\n# 旧\n")
    check("现有旧锚点默认阻止并排生成", raises(lambda: build_vault(
        book, "旧书", "旧书·总索引",
        [Card(folder="章节卡", name="第01章",
              frontmatter={"类型": "章节卡", "章号": 1})],
        "i", [("s", [])], library_dir=root,
    )))
    proposals = migration_plan(root)
    check("迁移计划不自动改名", os.path.exists(os.path.join(book, "第01章.md")))
    check("迁移计划提出书名锚点",
          any(item["proposed_anchor"] == "旧书·第01章" for item in proposals), proposals)


def t_markdown_audit_and_schema(tmp):
    lib = os.path.join(tmp, "audit")
    book = os.path.join(lib, "书")
    os.makedirs(book)
    write(os.path.join(book, "书·总索引.md"), """---
类型: 总索引
书: 书
---
# 索引
[[目标|普通别名]]
[[目标\\|普通正文错误转义]]
| 列 |
|---|
| [[目标\\|表格别名]] |
| [[目标|坏别名]] |
`[[行内代码]]`
```md
[[围栏代码]]
```
[[目标#标题]]
![[图.png]]
[[正文断链]]
[[双链]]
[[人物卡/目标二]]
""")
    write(os.path.join(book, "目标.md"), "---\n类型: 概念卡\n书: 书\n---\n# 目标\n")
    write(os.path.join(book, "人物卡", "目标二.md"),
          "---\n类型: 概念卡\n书: 书\n---\n# 目标二\n")
    write(os.path.join(book, "坏属性.md"), "---\nk: a: b: c\n---\n# 坏\n")
    write(os.path.join(book, "图.png"), "not-an-image")
    report = audit_library(lib)
    targets = {row[3] for row in report.dangling}
    check("普通正文错误转义被报告", len(report.escaped_alias) == 1, report.escaped_alias)
    check("表格未转义别名被报告", len(report.unescaped_table_alias) == 1)
    check("行内代码链接被忽略", "行内代码" not in targets)
    check("围栏代码链接被忽略", "围栏代码" not in targets)
    check("标题链接按目标文件解析", "目标" not in targets)
    check("附件嵌入可解析", "图.png" not in targets)
    check("正文画布断链被发现", "正文断链" in targets)
    check("幻影双链被发现", any(item[3] == "双链" for item in report.phantom))
    check("只在书目录有效的路径链接被发现",
          any(item[3] == "人物卡/目标二" for item in report.path_local_only))
    check("坏 YAML 被发现", len(report.bad_frontmatter) >= 1)

    nofm = os.path.join(tmp, "nofm")
    write(os.path.join(nofm, "书", "书·总索引.md"), "---\n类型: 总索引\n书: 书\n---\n# 索引\n")
    write(os.path.join(nofm, "书", "普通.md"), "# 无属性\n")
    nofm_report = audit_library(nofm)
    check("只有 no_frontmatter 时 ok 为 False", nofm_report.ok is False)
    check("no_frontmatter 被计数", len(nofm_report.no_frontmatter) == 1)

    schema = os.path.join(tmp, "schema")
    write(os.path.join(schema, "书", "书·总索引.md"), "---\n类型: 总索引\n书: 书\n---\n# 索引\n")
    write(os.path.join(schema, "书", "缺类型.md"), "---\n书: 书\n---\n# 卡\n")
    write(os.path.join(schema, "书", "坏tags.md"), "---\n类型: 概念卡\n书: 书\ntags: 字符串\n---\n")
    write(os.path.join(schema, "书", "混单位.md"),
          "---\n类型: 章节卡\n书: 书\n章号: 1\n篇号: 2\n---\n")
    write(os.path.join(schema, "书", "章.md"),
          "---\n类型: 章节卡\n书: 书\n章号: 1\n---\n")
    write(os.path.join(schema, "书", "篇.md"),
          "---\n类型: 章节卡\n书: 书\n篇号: 1\n---\n")
    write(os.path.join(schema, "书", "指标.md"),
          "---\n类型: 主要指标卡\n书: 书\n指标类型: 约束性\n目标值: 降低\n---\n")
    write(os.path.join(schema, "书", "待核验指标.md"),
          "---\n类型: 主要指标卡\n书: 书\n指标类型: 约束性\n目标值: 待核实\n"
          "来源: gov.cn\n原文标题: 示例文件\n原文定位: 表1\n核验日期: 2026-12-20\n"
          "核验状态: 待核实\n---\n")
    write(os.path.join(schema, "书", "假已核验指标.md"),
          "---\n类型: 主要指标卡\n书: 书\n指标类型: 约束性\n目标值: 待核实\n"
          "来源: gov.cn\n原文标题: 示例文件\n原文定位: 表1\n核验日期: 2026-12-20\n"
          "核验状态: 已核验\n---\n")
    schema_report = audit_library(schema)
    joined = "\n".join(item[1] for item in schema_report.schema_errors)
    check("缺少类型触发 schema 错误", "缺少必填字段：类型" in joined)
    check("tags 非列表触发错误", "tags 必须是列表" in joined)
    check("同卡混用章篇触发错误", "不能同时使用 章号 和 篇号" in joined)
    check("同书混用章篇触发错误", "同一本书混用了 章号 与 篇号" in joined)
    check("政策指标缺少来源字段触发错误", "缺少可核对来源字段" in joined)
    check("占位政策卡不能伪报已核验", "字段仍含待核实占位符" in joined)
    check("待核实政策卡进入 provenance 待办",
          any("尚未完成核验" in item[1] for item in schema_report.provenance_issues))

    for folder in ("甲", "乙"):
        write(os.path.join(schema, "书", folder, "同名.md"),
              "---\n类型: 概念卡\n书: 书\n---\n")
    duplicate_report = audit_library(schema)
    check("同书同名文件也被报告",
          any(name == "同名" and len(paths) == 2 for name, paths in duplicate_report.duplicate_names))


def t_fix_scope_and_json(tmp):
    lib = os.path.join(tmp, "fix")
    for book in ("甲书", "乙书"):
        write(os.path.join(lib, book, f"{book}·总索引.md"),
              f"---\n类型: 总索引\n书: {book}\n---\n# {book}\n裸写 [[双链]]\n")
        write(os.path.join(lib, book, "说明.md"),
              f"---\n类型: 概念卡\n书: {book}\n---\n```md\n[[双链]]\n```\n")
    changes = fix_backticks(lib, dry_run=False, book="甲书")
    check("--book 只修复指定书", all(item[0].startswith("甲书/") for item in changes), changes)
    check("乙书保持未改", "[[双链]]" in open(
        os.path.join(lib, "乙书", "乙书·总索引.md"), encoding="utf-8").read())
    check("代码围栏不被自动修复", "`双链`" not in open(
        os.path.join(lib, "甲书", "说明.md"), encoding="utf-8").read().split("```")[1])

    from link_audit import main as audit_main
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        audit_main([lib, "--book", "甲书", "--json"])
    try:
        payload = json.loads(output.getvalue())
    except json.JSONDecodeError:
        payload = {}
    check("--json 输出是纯 JSON", isinstance(payload, dict) and "ok" in payload, output.getvalue())


def t_report_compat_and_moc(tmp):
    vault = os.path.join(tmp, "compat")
    result = build_vault(vault, "书", "书·总索引", [card("卡")], "i", [("s", [])])
    check("BuildReport 保持 str 兼容", isinstance(result, str))
    check("BuildReport 可直接作为路径", os.path.isdir(result))
    check("BuildReport 保留结构化字段",
          hasattr(result, "written") and hasattr(result, "unresolved_links"))

    lib = os.path.join(tmp, "moc")
    for book, card_type in (
        ("经典书", "章节卡"), ("致用书", "金句卡"), ("小说书", "人物卡"),
    ):
        os.makedirs(os.path.join(lib, book))
        write(os.path.join(lib, book, f"{book}·总索引.md"),
              f"---\n类型: 总索引\n书: {book}\n---\n# 索引\n")
        frontmatter = {"类型": card_type, "书": book}
        if card_type == "金句卡":
            frontmatter["出处"] = "第一章"
        if card_type == "人物卡":
            frontmatter.update({"出处": book, "身份": "主角"})
        write(os.path.join(lib, book, f"{book}·卡一.md"),
              "---\n" + "\n".join(f"{key}: {value}" for key, value in frontmatter.items())
              + "\n---\n# 卡\n")
    path = build_library_moc(lib, dry_run=False)
    body = open(path, encoding="utf-8").read()
    check("库级 MOC 生成", os.path.exists(path))
    check("库级 MOC 带规范 frontmatter", "类型: 总索引" in body and "书: 读书笔记总库" in body)
    check("书型分组存在", "### 章节体经典" in body)
    check("入口使用唯一书名锚点", "[[经典书·总索引]]" in body)
    check("不再推荐相对书目录路径", "请用 `[[书/卡名]]`" not in body)
    body = body.replace(
        "<!-- reading-notes:manual:end -->",
        "- 我的阅读计划\n\n<!-- reading-notes:manual:end -->",
    )
    write(path, body)
    build_library_moc(lib, dry_run=False)
    check("MOC 重跑保留手工区", "我的阅读计划" in open(path, encoding="utf-8").read())
    repaired = audit_library(lib)
    check("生成器与审计器使用一致 schema",
          not any("读书笔记·总书库" in item[0] for item in repaired.schema_errors),
          repaired.schema_errors)


def main() -> int:
    print("reading-notes-obsidian 回归测试")
    tests = [
        t_yaml_scalars,
        t_path_safety,
        t_links_and_schema,
        t_unique_anchors_and_global,
        t_write_protection_and_atomic,
        t_legacy_migration,
        t_markdown_audit_and_schema,
        t_fix_scope_and_json,
        t_report_compat_and_moc,
    ]
    for function in tests:
        temp = tempfile.mkdtemp(prefix="rn-smoke-")
        try:
            print(f"\n> {function.__name__}")
            function(temp)
        finally:
            shutil.rmtree(temp, ignore_errors=True)
    print(f"\n{'全部通过' if _failed == 0 else '有失败'}：{_passed} 通过 / {_failed} 失败")
    return 0 if _failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
