# -*- coding: utf-8 -*-
"""
reading-notes-obsidian 的确定性回归测试（零依赖，不需要 PyYAML / pytest）。

    python3 evals/run_smoke.py          # 全部跑一遍，失败则退出码 1
    python3 evals/run_smoke.py -v       # 打印每个断言

覆盖的是「生成出来的库能不能用」这类可以机器判定的东西：
    YAML 标量          值不能因引号规则被截断/折叠/报错
    路径安全           folder 不能跳出 vault，name 不能含链接非法字符，~ 要展开
    双链完整性         悬空目标要被报出来
    跨书校验           library_dir 能发现同名卡
    落盘行为           dry_run 不写文件；merge 保留手工小节；overwrite=False 跳过
    属性               tags/aliases 进 frontmatter
    兼容性             BuildReport 必须是 str 子类（旧脚本把它当路径用）
    link_audit         断链/幻影/路径式/重名四类信号都要能测出来
    library MOC        能按书型分组并给出入口
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(SKILL, "lib"))

from build_vault import Card, BuildReport, build_vault, render_card, _yaml_scalar  # noqa: E402
from link_audit import audit_library, fix_backticks  # noqa: E402
from build_library_moc import build_library_moc  # noqa: E402

_pass, _fail, _verbose = 0, 0, "-v" in sys.argv


def check(name: str, cond: bool, detail: str = ""):
    global _pass, _fail
    if cond:
        _pass += 1
        if _verbose:
            print(f"  ✅ {name}")
    else:
        _fail += 1
        print(f"  ❌ {name}  {detail}")


def raises(fn, exc=ValueError) -> bool:
    try:
        fn()
    except exc:
        return True
    except Exception:                                     # noqa: BLE001
        return False
    return False


def _yaml_parse(text: str) -> dict:
    """用 PyYAML 校验 frontmatter；没装就退化为「不含未加引号的行内注释」。"""
    fm = text.split("---")[1]
    try:
        import yaml
        return yaml.safe_load(fm) or {}
    except ImportError:
        return {}


# ------------------------------------------------------------------ 用例

def t_yaml_scalars(tmp):
    """A1/A2/A3：会截断、会报错、会折叠的值。"""
    cases = ["核心 #1", "- 项目符号", "? 问号", "a: b", "2024", "1.5", "yes", "null",
             "~", " 前导空格", "#井号开头", "多行\n第二行", "12:30", "0x1f", "第01章"]
    for raw in cases:
        rendered = _yaml_scalar(raw)
        parsed = _yaml_parse(f"---\nk: {rendered}\n---\n")
        if parsed:                                        # 装了 PyYAML 才有意义
            check(f"YAML round-trip {raw!r}", parsed.get("k") == raw,
                  f"得到 {parsed.get('k')!r}")
        else:
            check(f"YAML 引号 {raw!r}", "\n" not in rendered.replace("\\n", ""),
                  f"引号规则异常：{rendered!r}")


def t_path_safety(tmp):
    """A4/A5/A6：越界写入、非法卡名、~ 不展开。"""
    vault = os.path.join(tmp, "escape_vault")
    check("folder .. 被拦截", raises(lambda: build_vault(
        base_dir=vault, book_title="t", index_name="idx",
        cards=[Card(folder="../../escaped", name="c", sections=[("x", "y")])],
        index_intro="i", index_sections=[("s", [])], library_dir=None)),
        "没有抛 ValueError")
    check("越界后未落盘", not os.path.exists(os.path.join(tmp, "escaped")))

    for bad in ("a|b", "c[d]", "x#y", "e/f"):
        check(f"非法卡名 {bad!r} 被拦截", raises(lambda b=bad: build_vault(
            base_dir=os.path.join(tmp, "n" + str(abs(hash(bad)) % 99)),
            book_title="t", index_name="idx",
            cards=[Card(folder="", name=b, sections=[("x", "y")])],
            index_intro="i", index_sections=[("s", [])])), "没有抛 ValueError")

    # 总索引名与卡同名会覆盖卡片内容，必须拦截
    check("索引名与卡同名被拦截", raises(lambda: build_vault(
        base_dir=os.path.join(tmp, "collide"), book_title="t", index_name="卡A",
        cards=[Card(name="卡A", sections=[("x", "y")])],
        index_intro="i", index_sections=[("s", [])])), "没有抛 ValueError")
    check("索引名冲突时未落盘", not os.path.exists(os.path.join(tmp, "collide")))

    # ~ 必须展开成真实 home，而不是字面量目录
    home_probe = os.path.join(tmp, "..", "rn_smoke_home_probe")
    rel = "~/rn_smoke_home_probe"
    report = build_vault(base_dir=rel, book_title="t", index_name="idx",
                         cards=[Card(name="c1", sections=[("x", "y")])],
                         index_intro="i", index_sections=[("s", [])], overwrite=True)
    check("~ 展开为真实路径", os.path.isabs(report.base_dir) and "~" not in report.base_dir,
          report.base_dir)
    if os.path.isdir(os.path.expanduser(rel)):
        shutil.rmtree(os.path.expanduser(rel))


def t_links_and_duplicates(tmp):
    """双链完整性 + 跨书同名卡。"""
    lib = os.path.join(tmp, "lib")
    os.makedirs(os.path.join(lib, "旧书"), exist_ok=True)
    open(os.path.join(lib, "旧书", "同名卡.md"), "w", encoding="utf-8").write("# 同名卡\n")
    open(os.path.join(lib, "旧书", "旧书·总索引.md"), "w", encoding="utf-8").write("# 旧书·总索引\n")

    report = build_vault(
        base_dir=os.path.join(lib, "新书"), book_title="新书", index_name="新书·总索引",
        cards=[Card(folder="", name="同名卡", sections=[("x", "y")],
                    links={"关联": ["不存在的卡"]}, tags=["系统"], aliases=["Self-org"])],
        index_intro="i",
        index_sections=[("s", ["- [[同名卡]] — 有", "- [[幽灵卡]] — 无"])],
        cross_links=["- 跨书：[[旧书·总索引]]"],
        library_dir=lib, overwrite=True)

    check("悬空目标被报告", "不存在的卡" in report.unresolved_links, report.unresolved_links)
    check("索引里的悬空也被报告", "幽灵卡" in report.unresolved_links)
    check("已知的跨书目标不算悬空", "旧书·总索引" not in report.unresolved_links)
    check("跨书同名卡被报告", any("同名卡" in d for d in report.duplicates), report.duplicates)
    check("report.ok 在有问题时为 False", report.ok is False)

    strict_ok = raises(lambda: build_vault(
        base_dir=os.path.join(lib, "strict"), book_title="s", index_name="s·总索引",
        cards=[Card(name="卡", sections=[("x", "y")], links={"r": ["缺失"]})],
        index_intro="i", index_sections=[("s", [])], strict=True))
    check("strict=True 会抛错", strict_ok)

    # 卡面内容
    card = render_card(Card(name="卡A", sections=[("x", "y")], tags=["t1"], aliases=["别名A"]),
                       "索引")
    check("tags 进 frontmatter", "tags:" in card and "- t1" in card)
    check("aliases 进 frontmatter", "aliases:" in card and "- 别名A" in card)
    check("默认不再重复正文 #tag", "#t1" not in card.split("---")[2])

    # frontmatter 已有 tags/aliases 时，Card 上的值必须并入，不能静默丢弃
    merged = render_card(Card(name="卡B", sections=[("x", "y")],
                              frontmatter={"tags": ["原有"], "aliases": ["原别名"]},
                              tags=["新增", "原有"], aliases=["新别名"]), "索引")
    check("frontmatter 已有 tags 时并入 Card.tags", "- 新增" in merged and "- 原有" in merged)
    check("合并去重不重复", merged.count("- 原有") == 1)
    check("frontmatter 已有 aliases 时并入 Card.aliases", "- 新别名" in merged and "- 原别名" in merged)


def t_write_behaviour(tmp):
    """dry_run 不落盘、merge 保留手工小节、overwrite=False 跳过。"""
    vault = os.path.join(tmp, "write")
    os.makedirs(vault, exist_ok=True)
    probe = os.path.join(vault, "第01章.md")
    open(probe, "w", encoding="utf-8").write("旧内容")

    before = set(os.listdir(vault))
    build_vault(base_dir=vault, book_title="w", index_name="w·总索引",
                cards=[Card(name="第01章", sections=[("x", "y")]),
                       Card(name="第02章", sections=[("x", "y")])],
                index_intro="i", index_sections=[("s", ["- [[第01章]]"])], dry_run=True)
    check("dry_run 不新增文件", set(os.listdir(vault)) == before, set(os.listdir(vault)) - before)

    build_vault(base_dir=vault, book_title="w", index_name="w·总索引",
                cards=[Card(name="第01章", sections=[("x", "y")]),
                       Card(name="第02章", sections=[("x", "y")])],
                index_intro="i", index_sections=[("s", ["- [[第01章]]"])], overwrite=False)
    check("overwrite=False 保留旧卡",
          open(probe, encoding="utf-8").read() == "旧内容")

    idx = os.path.join(vault, "w·总索引.md")
    with open(idx, "a", encoding="utf-8") as fh:
        fh.write("\n## 📝 手工笔记\n\n- 我手写的\n")
    build_vault(base_dir=vault, book_title="w", index_name="w·总索引",
                cards=[Card(name="第02章", sections=[("x", "y")])],
                index_intro="新 i", index_sections=[("s", ["- [[第02章]]"])],
                index_mode="merge", overwrite=True)
    merged = open(idx, encoding="utf-8").read()
    check("merge 保留手工笔记", "我手写的" in merged)
    check("merge 同时写入新内容", "新 i" in merged)


def t_report_compat(tmp):
    """BuildReport 必须能当路径用（旧脚本 `base_dir = build_vault(...)`）。"""
    r = build_vault(base_dir=os.path.join(tmp, "compat"), book_title="c", index_name="c·总索引",
                    cards=[Card(name="卡", sections=[("x", "y")])],
                    index_intro="i", index_sections=[("s", [])])
    check("BuildReport 是 str", isinstance(r, str))
    check("str(r) 可直接拼路径", os.path.isdir(os.path.join(r, "")) or os.path.isdir(str(r)))
    check("有结构化字段", hasattr(r, "written") and hasattr(r, "unresolved_links"))


def t_link_audit(tmp):
    """link_audit 要能测出四类信号。"""
    root = os.path.join(tmp, "auditlib")
    os.makedirs(os.path.join(root, "书A", "卡片"), exist_ok=True)
    os.makedirs(os.path.join(root, "书B"), exist_ok=True)
    os.makedirs(os.path.join(root, "书C"), exist_ok=True)

    open(os.path.join(root, "书A", "书A·总索引.md"), "w", encoding="utf-8").write(
        "---\n类型: 总索引\n---\n\n"
        "# 书A·总索引\n"
        "| 1 | [[卡片/人物甲]] |\n"                       # 路径式（书内相对）
        "| 2 | [[不存在的卡]] |\n"                        # 真断链
        "说明：跨书 [[双链]] 可直接跳转。\n"                 # 幻影
        "反例：`[[卡片/人物甲]]` 应被忽略。\n")             # 反引号内应忽略
    open(os.path.join(root, "书A", "卡片", "人物甲.md"), "w", encoding="utf-8").write(
        "---\n类型: 人物卡\n---\n\n# 人物甲\n\n[[书A·总索引]]\n")
    open(os.path.join(root, "书B", "同名卡.md"), "w", encoding="utf-8").write(
        "---\n类型: 概念卡\n---\n\n# 同名卡\n")
    open(os.path.join(root, "书C", "同名卡.md"), "w", encoding="utf-8").write(
        "---\n类型: 概念卡\n---\n\n# 同名卡\n")
    open(os.path.join(root, "书B", "坏属性.md"), "w", encoding="utf-8").write(
        "---\nk: a: b: c\n---\n\n# 坏属性\n")

    rep = audit_library(root)
    targets = {t for _b, _f, _l, t in rep.dangling}
    check("测出断链", "不存在的卡" in targets, targets)
    check("反引号内的链接不算断链", "卡片/人物甲" not in targets)
    check("测出路径式链接", any("卡片/人物甲" in t for _b, _f, _l, t in rep.path_local_only))
    check("测出幻影双链", any(w == "双链" for _b, _f, _l, w in rep.phantom))
    check("测出跨书同名卡", any(n == "同名卡" for n, _books in rep.duplicate_names),
          rep.duplicate_names)
    check("测出坏 frontmatter", len(rep.bad_frontmatter) >= 1, rep.bad_frontmatter)

    changes = fix_backticks(root, dry_run=True)
    check("fix_backticks 找得到改动点", len(changes) >= 1, changes)
    check("dry_run 不改文件",
          "[[双链]]" in open(os.path.join(root, "书A", "书A·总索引.md"), encoding="utf-8").read())

    # 修完之后幻影应消失
    fix_backticks(root, dry_run=False)
    rep2 = audit_library(root)
    check("改写后幻影清零", not rep2.phantom, rep2.phantom)

    # 单本书 vs 库根 的判定：库级 MOC 落在根层时不能把整个库误判成一本书
    build_library_moc(root, dry_run=False)
    rep3 = audit_library(root)
    check("有库级 MOC 时仍识别为库根", rep3.single_book is False, rep3.single_book)
    check("库根模式下书数不变", len(rep3.books) >= 3, rep3.books.keys())

    # 反过来：把工具指向单本书目录时，不能把卡片子目录当成「书」
    one = os.path.join(tmp, "单本")
    os.makedirs(os.path.join(one, "概念卡"), exist_ok=True)
    open(os.path.join(one, f"{os.path.basename(one)}·总索引.md"), "w", encoding="utf-8").write(
        "# 总索引\n")
    open(os.path.join(one, "概念卡", "卡X.md"), "w", encoding="utf-8").write(
        "---\n类型: 概念卡\n---\n\n# 卡X\n")
    rep_one = audit_library(one)
    check("单本书目录被识别为 single_book", rep_one.single_book is True)
    check("单本书模式不误报缺总索引", not rep_one.missing_index, rep_one.missing_index)


def t_library_moc(tmp):
    """库级 MOC：按书型分组 + 入口链接 + 手工区保留。"""
    root = os.path.join(tmp, "moclib")
    for book, card_type in (("经典书", "章节卡"), ("致用书", "金句卡"), ("小说书", "人物卡")):
        os.makedirs(os.path.join(root, book), exist_ok=True)
        open(os.path.join(root, book, f"{book}·总索引.md"), "w", encoding="utf-8").write(
            f"---\n类型: 总索引\n---\n\n# {book}·总索引\n")
        open(os.path.join(root, book, "卡一.md"), "w", encoding="utf-8").write(
            f"---\n类型: {card_type}\n---\n\n# 卡一\n")

    path = build_library_moc(root, dry_run=False)
    body = open(path, encoding="utf-8").read()
    check("MOC 文件已生成", os.path.exists(path))
    check("按书型分组：章节体经典", "### 章节体经典" in body)
    check("按书型分组：致用/箴言类", "### 致用/箴言类" in body)
    check("按书型分组：小说/文学类", "### 小说/文学类" in body)
    check("入口链接指向各书总索引", "[[经典书·总索引]]" in body)

    with open(path, "a", encoding="utf-8") as fh:
        fh.write("\n- 我的阅读计划\n")
    build_library_moc(root, dry_run=False)
    check("重跑保留手工区", "我的阅读计划" in open(path, encoding="utf-8").read())


def main() -> int:
    print("reading-notes-obsidian 回归测试")
    tests = [t_yaml_scalars, t_path_safety, t_links_and_duplicates,
             t_write_behaviour, t_report_compat, t_link_audit, t_library_moc]
    for fn in tests:
        tmp = tempfile.mkdtemp(prefix="rn-smoke-")
        cwd = os.getcwd()
        try:
            os.chdir(tmp)
            print(f"\n▶ {fn.__name__}")
            fn(tmp)
        finally:
            os.chdir(cwd)
            shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n{'✅ 全部通过' if _fail == 0 else '❌ 有失败'}：{_pass} 通过 / {_fail} 失败")
    return 0 if _fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
