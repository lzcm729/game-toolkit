# -*- coding: utf-8 -*-
"""build_page.py：裁决单.json 校验与注入。

规则来自 SKILL.md「写题」一节：裁决题恰好一个倾向、确认题不设倾向、选项 2～3 个、id 全局唯一、
不在单上的组不空也不重名；这些靠脚本拦，比靠 agent 自觉稳。引文核对见后半部分。
"""
from __future__ import annotations

import copy
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import build_page as bp  # noqa: E402

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "裁决单.example.json"


def _load():
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def _write(tmp_path, data, name="裁决单.json"):
    p = tmp_path / name
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return p


def test_example_validates_and_builds(tmp_path, capsys):
    src = _write(tmp_path, _load())
    assert bp.main([str(src)]) == 0
    out = tmp_path / "裁决单.html"
    html = out.read_text(encoding="utf-8")
    assert "fonts.googleapis" not in html, "本地页面不能依赖网络"
    assert "const GROUPS" in html and "const OUTSIDE" in html
    assert "<title>" + _load()["page"]["title"] + "</title>" in html
    assert "DATA-BEGIN" not in html
    msg = capsys.readouterr().out
    assert "裁决单.html" in msg


def test_storage_key_is_deterministic_and_per_page():
    a = bp.storage_key({"title": "甲", "eyebrow": "x", "date": "2026-09-22"})
    b = bp.storage_key({"title": "甲", "eyebrow": "x", "date": "2026-09-22"})
    c = bp.storage_key({"title": "乙", "eyebrow": "x", "date": "2026-09-22"})
    assert a == b and a != c and a.startswith("rulings-2026-09-22-")


@pytest.mark.parametrize("mutate, needle", [
    (lambda d: d["groups"][0]["items"].append(copy.deepcopy(d["groups"][0]["items"][0])), "id 重复"),
    (lambda d: d["groups"][0]["items"][0]["opts"].__setitem__(1, ["B", "另一个倾向", "", 1]), "恰好一个倾向"),
    (lambda d: d["groups"][0]["items"][0]["opts"][0].__setitem__(3, 0), "恰好一个倾向"),
    (lambda d: d["groups"][0]["items"][0]["opts"].pop(), "2～3 个"),
    (lambda d: d["groups"][0]["items"][0]["opts"].extend([["C", "c", ""], ["D", "d", ""]]), "2～3 个"),
    (lambda d: d["groups"][0]["items"][0].__setitem__("ctx", ""), "ctx"),
    (lambda d: d["outside"].append(["直接进 issue，不用你拍", ["x"]]), None),  # 项目自己的去向：合法
    (lambda d: d["outside"].append(["我会顺手改的", ["y"]]), "组名「我会顺手改的」重复"),
    (lambda d: d["outside"].append(["  ", ["y"]]), "组名不能空"),
    (lambda d: d["outside"].append(["只有空白", [" ", ""]]), "没有内容"),
    (lambda d: d["page"].__setitem__("date", "9/22"), "date"),
    (lambda d: d["groups"][0]["items"][0]["opts"][0].__setitem__(0, "A"), None),  # 合法：不报
])
def test_validation_errors(mutate, needle):
    data = _load()
    mutate(data)
    errors, _warnings = bp.validate(data)
    if needle is None:
        assert errors == []
    else:
        assert any(needle in e for e in errors), errors


def test_invalid_input_writes_nothing(tmp_path, capsys):
    data = _load()
    data["groups"][0]["items"][0]["opts"][0][3] = 0  # 没有倾向了
    src = _write(tmp_path, data)
    assert bp.main([str(src)]) == 1
    assert not (tmp_path / "裁决单.html").exists()
    assert "恰好一个倾向" in capsys.readouterr().err


def test_code_names_in_title_or_ctx_only_warn(tmp_path, capsys):
    data = _load()
    data["groups"][0]["items"][0]["title"] = "InventoryComponent::AddItem 要不要改"
    data["groups"][0]["items"][0]["ctx"] = "现在 max_slots 是 24。"
    errors, warnings = bp.validate(data)
    assert errors == []
    assert len(warnings) >= 2
    src = _write(tmp_path, data)
    assert bp.main([str(src)]) == 0
    assert "提醒" in capsys.readouterr().err


def test_status_banner_rendered_only_when_filled(tmp_path):
    """落地后把提交号、账本条目号写进 page.status 重建，页面顶上要能看见；没填就不渲染。"""
    data = _load()
    data["page"]["status"] = "已落地：提交 abc1234，账本 #0042"
    src = _write(tmp_path, data)
    assert bp.main([str(src)]) == 0
    html = (tmp_path / "裁决单.html").read_text(encoding="utf-8")
    assert "已落地：提交 abc1234，账本 #0042" in html
    assert 'id="status"' in html
    data["page"]["status"] = ""
    _write(tmp_path, data)
    assert bp.main([str(src)]) == 0
    data["page"].pop("status")
    _write(tmp_path, data)
    assert bp.main([str(src)]) == 0


def test_status_must_be_string():
    data = _load()
    data["page"]["status"] = ["不是字符串"]
    errors, _ = bp.validate(data)
    assert any("status" in e for e in errors), errors


def _quote_sheet(*quotes):
    """一题一组的最小裁决单，quotes 是 [出处, 原文] 列表。"""
    data = _load()
    item = data["groups"][0]["items"][0]
    item["quotes"] = [list(q) for q in quotes]
    data["groups"] = [{"id": "g", "title": "组", "items": [item]}]
    return data


def _repo(tmp_path, files):
    root = tmp_path / "repo"
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return root


def test_quote_found_verbatim_with_right_line(tmp_path):
    root = _repo(tmp_path, {"docs/战斗规则.md": "# 标题\n\n血量归零即出局，本局不再回到场上。\n"})
    warnings, c = bp.check_quotes(_quote_sheet(["战斗规则.md:3", "血量归零即出局，本局不再回到场上。"]), root)
    assert warnings == [] and c["ok"] == 1 and c["bad"] == 0


def test_quote_ignores_whitespace_width_and_markdown(tmp_path):
    root = _repo(tmp_path, {"a.md": "**快捷栏** 占背包前四格（[物品规则](https://x)，2026-09-15）\n"})
    warnings, c = bp.check_quotes(_quote_sheet(["a.md 第 1 行", "快捷栏占背包前四格(物品规则, 2026-09-15)"]), root)
    assert warnings == [] and c["ok"] == 1


def test_quote_line_mismatch_reports_actual_line(tmp_path):
    root = _repo(tmp_path, {"a.md": "\n".join(["x"] * 9 + ["倒地后队友可以拉起"])})
    warnings, c = bp.check_quotes(_quote_sheet(["a.md:3", "倒地后队友可以拉起"]), root)
    assert c["bad"] == 1 and "第 10 行" in warnings[0] and "第 3 行" in warnings[0]


def test_section_number_is_not_a_line_number(tmp_path):
    root = _repo(tmp_path, {"a.md": "\n".join(["x"] * 9 + ["这句在第 10 行"])})
    warnings, c = bp.check_quotes(_quote_sheet(["a.md 第 3 节", "这句在第 10 行"],
                                               ["a.md（附篇）第 10 行", "这句在第 10 行"]), root)
    assert warnings == [] and c["ok"] == 2


def test_quote_not_found_suggests_closest_line(tmp_path):
    root = _repo(tmp_path, {"a.md": "第一行\n多人模式下队友可以拉起、救援。\n"})
    warnings, c = bp.check_quotes(_quote_sheet(["a.md:2", "多人模式下队友可以复活、救援。"]), root)
    assert c["bad"] == 1 and "找不到" in warnings[0] and "第 2 行" in warnings[0]


def test_quote_ellipsis_fragments_must_appear_in_order(tmp_path):
    root = _repo(tmp_path, {"a.md": "每个房间最多放三个宝箱，离开再回来也不会多刷。\n"})
    ok, c1 = bp.check_quotes(_quote_sheet(["a.md", "每个房间最多放三个宝箱……不会多刷。"]), root)
    bad, c2 = bp.check_quotes(_quote_sheet(["a.md", "不会多刷……每个房间最多放三个宝箱"]), root)
    assert ok == [] and c1["ok"] == 1 and c2["bad"] == 1


def test_quote_without_repo_file_is_skipped_and_missing_file_is_reported(tmp_path):
    root = _repo(tmp_path, {"a.md": "x\n"})
    warnings, c = bp.check_quotes(_quote_sheet(["设计账本 2026-09-22 第 33 条", "数值只在参数表里改"],
                                               ["不存在.md:4", "随便一句"]), root)
    assert c["skipped"] == 1 and c["bad"] == 1 and "不存在.md" in warnings[0]


def test_same_name_file_prefers_the_sheets_own_directory(tmp_path):
    root = _repo(tmp_path, {"docs/design/商店.md": "商店每天刷新一次货架。\n",
                            "docs/design/物品.md": "背包前四格为快捷栏。\n",
                            "docs/old/商店.md": "旧稿：商店每周刷新。\n"})
    warnings, c = bp.check_quotes(_quote_sheet(["docs/design/物品.md", "背包前四格为快捷栏。"],
                                               ["商店.md", "商店每天刷新一次货架。"]), root)
    assert warnings == [] and c["ok"] == 2


def test_same_name_file_without_any_hint_asks_for_full_path(tmp_path):
    root = _repo(tmp_path, {"x/商店.md": "同一句。\n", "y/商店.md": "同一句。\n"})
    warnings, c = bp.check_quotes(_quote_sheet(["商店.md", "同一句。"]), root)
    assert c["bad"] == 1 and "写全路径" in warnings[0]


def test_file_name_with_space_and_csv_rows(tmp_path):
    csv_text = 'id,特点\nEnemy_A,"会隐身。\n只在夜晚出现。"\nEnemy_B,普通\n'
    root = _repo(tmp_path, {"系统 总览/系统 总览.md": "a\n出处只有两种。\n", "敌人表/第一版.csv": csv_text})
    warnings, c = bp.check_quotes(_quote_sheet(["总览页「统一口径」，系统 总览.md:2", "出处只有两种。"],
                                               ["敌人表/第一版.csv 第 2 行［特点］", "只在夜晚出现。"]), root)
    assert warnings == [] and c["ok"] == 2


def test_main_warns_on_bad_quote_but_still_builds(tmp_path, capsys):
    root = _repo(tmp_path, {"a.md": "现行说法。\n"})
    src = _write(tmp_path, _quote_sheet(["a.md:1", "旧说法。"]))
    assert bp.main([str(src), "--root", str(root)]) == 0
    assert (tmp_path / "裁决单.html").exists()
    captured = capsys.readouterr()
    assert "找不到" in captured.err and "1 条有问题" in captured.out


# ---- 以下是 4.12.0 独立评审复现过的边界 ----

def test_file_deleted_from_worktree_warns_instead_of_crashing(tmp_path):
    root = _repo(tmp_path, {"a.md": "原文\n"})
    for cmd in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"],
                ["add", "."], ["commit", "-qm", "x"]):
        subprocess.run(["git", "-C", str(root), *cmd], check=True, capture_output=True)
    (root / "a.md").unlink()
    warnings, c = bp.check_quotes(_quote_sheet(["a.md:1", "原文"]), root)
    assert c["bad"] == 1 and "没核" in warnings[0]


def test_written_directory_must_match(tmp_path):
    root = _repo(tmp_path, {"current/a.md": "新句\n", "old/a.md": "旧句\n"})
    warnings, c = bp.check_quotes(_quote_sheet(["typo/a.md:1", "旧句"]), root)
    assert c["bad"] == 1 and "typo/a.md" in warnings[0] and "current/a.md" in warnings[0]


def test_only_the_first_file_in_a_source_is_checked(tmp_path):
    root = _repo(tmp_path, {"a.md": "别的话\n", "docs/b.md": "这句只在 b 里\n"})
    warnings, c = bp.check_quotes(_quote_sheet(["a.md:1（参考 docs/b.md）", "这句只在 b 里"]), root)
    assert c["bad"] == 1 and "a.md" in warnings[0]


def test_same_name_copy_found_only_by_content_is_not_verified(tmp_path):
    root = _repo(tmp_path, {"current/a.md": "新句\n", "old/a.md": "旧句\n"})
    warnings, c = bp.check_quotes(_quote_sheet(["a.md", "旧句"]), root)
    assert c["bad"] == 1 and "old/a.md" in warnings[0] and "写全路径" in warnings[0]


def test_one_shared_top_directory_is_not_enough_to_pick_a_copy(tmp_path):
    root = _repo(tmp_path, {"docs/design/other.md": "锚点\n", "docs/archive/a.md": "旧句\n", "official/a.md": "新句\n"})
    warnings, c = bp.check_quotes(_quote_sheet(["docs/design/other.md", "锚点"], ["a.md", "旧句"]), root)
    assert c["ok"] == 1 and c["bad"] == 1 and "写全路径" in warnings[0]


def test_single_char_fragment_and_literal_star_are_kept(tmp_path):
    root = _repo(tmp_path, {"a.md": "甲乙\n扣除 2*3 个道具。\n"})
    _, c1 = bp.check_quotes(_quote_sheet(["a.md", "甲乙……错"]), root)
    _, c2 = bp.check_quotes(_quote_sheet(["a.md", "扣除23个道具。"]), root)
    _, c3 = bp.check_quotes(_quote_sheet(["a.md:2", "扣除 2*3 个道具。"]), root)
    assert c1["bad"] == 1 and c2["bad"] == 1 and c3["ok"] == 1


def test_csv_cells_are_compared_unescaped_even_when_huge(tmp_path):
    big = "x" * 200000
    csv_text = 'id,text\n1,"他说""可以"""\n2,"%s\n\n目标内容"\n' % big
    root = _repo(tmp_path, {"t.csv": csv_text})
    warnings, c = bp.check_quotes(_quote_sheet(["t.csv 第 2 行", '他说"可以"'], ["t.csv 第 3 行", "目标内容"]), root)
    assert warnings == [] and c["ok"] == 2


def test_line_number_is_exact_and_a_range_must_cover_the_whole_quote(tmp_path):
    root = _repo(tmp_path, {"a.md": "甲乙\nx\nx\nx\nx\n丙丁\n"})
    w1, _ = bp.check_quotes(_quote_sheet(["a.md:2", "甲乙"]), root)
    w2, _ = bp.check_quotes(_quote_sheet(["a.md:1-2", "甲乙……丙丁"]), root)
    w3, c3 = bp.check_quotes(_quote_sheet(["a.md:1-6", "甲乙……丙丁"]), root)
    assert "第 1 行" in w1[0] and "1～6" in w2[0] and w3 == [] and c3["ok"] == 1


def test_blockquote_prefix_and_fullwidth_ellipsis_are_normalized(tmp_path):
    root = _repo(tmp_path, {"a.md": "> 甲乙\n> 丙丁，中间的话，戊己\n"})
    warnings, c = bp.check_quotes(_quote_sheet(["a.md:1", "甲乙丙丁"], ["a.md", "甲乙．．．戊己"]), root)
    assert warnings == [] and c["ok"] == 2


def test_source_path_and_line_number_variants(tmp_path):
    root = _repo(tmp_path, {"docs/a.md": "第一句\n第二句\n"})
    warnings, c = bp.check_quotes(_quote_sheet(["docs\\a.md:1", "第一句"], ["`a.md`：2", "第二句"],
                                               ["a.md 第 3 节，第 2 行", "第二句"]), root)
    assert warnings == [] and c["ok"] == 3


def test_tip_shows_the_changed_words_and_flags_version_rows(tmp_path):
    root = _repo(tmp_path, {"a.md": "组队时队友倒地可以拉起、救援。\n\n# 版本历史\n\n| v1 | 旧说：宝箱归哪一类仍待属主定。 |\n"})
    w1, _ = bp.check_quotes(_quote_sheet(["a.md:1", "组队时队友倒地可以复活、救援。"]), root)
    w2, _ = bp.check_quotes(_quote_sheet(["a.md", "宝箱归哪一类仍待属主定，没有结论。"]), root)
    assert "复活" in w1[0] and "拉起" in w1[0]
    assert "版本记录" in w2[0]


def test_written_path_must_match_in_full(tmp_path):
    root = _repo(tmp_path, {"docs/design/a.md": "旧句\n", "docs/系统 总览.md": "旧句\n"})
    w, c = bp.check_quotes(_quote_sheet(["typo/design/a.md:1", "旧句"], ["typo/系统 总览.md:1", "旧句"],
                                        ["design/a.md:1", "旧句"], ["docs/系统 总览.md:1", "旧句"]), root)
    assert c["bad"] == 2 and c["ok"] == 2 and "typo/design/a.md" in w[0]


def test_double_extension_is_read_as_one_file_name(tmp_path):
    root = _repo(tmp_path, {"docs/a.md.backup.md": "现行句\n", "docs/a.md": "旧句\n"})
    w, c = bp.check_quotes(_quote_sheet(["docs/a.md.backup.md:1", "旧句"], ["docs/a.md.backup.md:1", "现行句"]), root)
    assert c["bad"] == 1 and c["ok"] == 1 and "a.md.backup.md" in w[0]


def test_bold_markers_are_dropped_from_the_file_only(tmp_path):
    """引文是渲染后的文字；文件里的粗体记号去掉，跨行的也去，「2**3」和转义的 \\*\\* 按字面留着。"""
    root = _repo(tmp_path, {"a.md": "结果为 2**3。\n规则标记为 \\*\\*。\n**加粗**的说法。\n"
                                     "按日期为准；**判口径以最新\n裁决为准**\n"})
    _, c1 = bp.check_quotes(_quote_sheet(["a.md:1", "结果为23。"]), root)
    w2, c2 = bp.check_quotes(_quote_sheet(["a.md:2", "规则标记为 **。"], ["a.md:3", "加粗的说法。"],
                                          ["a.md 第 4～5 行", "按日期为准；判口径以最新裁决为准"]), root)
    assert c1["bad"] == 1 and w2 == [] and c2["ok"] == 3


def test_quote_copied_with_its_line_prefix_still_matches(tmp_path):
    root = _repo(tmp_path, {"a.md": "> 甲乙\n## 规则\n- 扣除两个道具\n"})
    w, c = bp.check_quotes(_quote_sheet(["a.md:1", "> 甲乙"], ["a.md:2", "## 规则"], ["a.md:3", "- 扣除两个道具"]), root)
    assert w == [] and c["ok"] == 3


def test_line_number_of_a_later_file_is_not_borrowed(tmp_path):
    root = _repo(tmp_path, {"a.md": "正确原文\n", "b.md": "x\n"})
    w, c = bp.check_quotes(_quote_sheet(["a.md（参考 b.md 第 99 行）", "正确原文"]), root)
    assert w == [] and c["ok"] == 1


def test_empty_quote_from_a_repo_file_is_reported(tmp_path):
    root = _repo(tmp_path, {"a.md": "x\n"})
    w, c = bp.check_quotes(_quote_sheet(["a.md:1", "……"]), root)
    assert c["bad"] == 1 and "空的" in w[0]


def test_closest_line_search_stays_fast_on_a_huge_line(tmp_path):
    root = _repo(tmp_path, {"a.md": "甲乙" * 500000 + "终点内容\n短的一行，甲乙甲乙不存在\n"})
    t = time.time()
    w, c = bp.check_quotes(_quote_sheet(["a.md", "甲乙" * 60 + "不存在"]), root)
    assert c["bad"] == 1 and time.time() - t < 3


def test_non_utf8_file_is_reported_not_misread(tmp_path):
    root = _repo(tmp_path, {"a.md": "x\n"})
    (root / "a.md").write_bytes("现行规则\n".encode("gbk"))
    warnings, c = bp.check_quotes(_quote_sheet(["a.md:1", "现行规则"]), root)
    assert c["bad"] == 1 and "UTF-8" in warnings[0]


def test_long_repetitive_file_stays_fast(tmp_path):
    root = _repo(tmp_path, {"a.md": "甲乙" * 100000 + "终点内容\n"})
    t = time.time()
    _, c = bp.check_quotes(_quote_sheet(["a.md", "甲乙……终点内容"], ["a.md", "甲乙……不存在"]), root)
    assert c["ok"] == 1 and time.time() - t < 2


def test_script_tag_in_text_cannot_break_page(tmp_path):
    data = _load()
    data["groups"][0]["items"][0]["ctx"] = "有人在文档里写了 </script><b>x</b>"
    src = _write(tmp_path, data)
    assert bp.main([str(src)]) == 0
    html = (tmp_path / "裁决单.html").read_text(encoding="utf-8")
    assert html.count("</script>") == 1


def _confirmation(**over):
    item = {"id": "F9", "kind": "confirmation", "title": "请确认：倒地状态还有没有别的系统在读",
            "ctx": "只有属主记得任务、成就这类系统读不读倒地状态。",
            "opts": [["A", "没有", "倒地状态只有拉起逻辑在读。"], ["B", "有，备注写是哪些", "名单见备注。"]],
            "note_required": ["B"]}
    item.update(over)
    return item


def test_confirmation_without_tendency_validates():
    """确认题问的是事实，不设倾向；也不要求两处原文。"""
    data = _load()
    data["groups"][1]["items"].append(_confirmation())
    errors, _ = bp.validate(data)
    assert errors == []


def test_confirmation_with_tendency_is_rejected():
    """确认题带倾向，「空着的全填成倾向」会替属主填上没核过的事实。"""
    data = _load()
    item = _confirmation()
    item["opts"][0] = ["A", "没有", "倒地状态只有拉起逻辑在读。", 1]
    data["groups"][1]["items"].append(item)
    errors, _ = bp.validate(data)
    assert any("确认题不设倾向" in e for e in errors), errors


def test_ruling_still_needs_exactly_one_tendency_when_kind_is_explicit():
    data = _load()
    data["groups"][0]["items"][0]["kind"] = "ruling"
    data["groups"][0]["items"][0]["opts"][0][3] = 0
    errors, _ = bp.validate(data)
    assert any("恰好一个倾向" in e for e in errors), errors


def test_unknown_kind_is_rejected():
    data = _load()
    data["groups"][1]["items"].append(_confirmation(kind="survey"))
    errors, _ = bp.validate(data)
    assert any("kind" in e for e in errors), errors


def test_note_required_must_name_existing_options():
    data = _load()
    data["groups"][1]["items"].append(_confirmation(note_required=["Z"]))
    errors, _ = bp.validate(data)
    assert any("note_required" in e for e in errors), errors


def test_confirmation_render_hook_is_included(tmp_path):
    """只证明渲染钩子进了页面；标签是否真的出现、填倾向是否跳过，要在浏览器里看，这里测不到。"""
    data = _load()
    data["groups"][1]["items"].append(_confirmation())
    src = _write(tmp_path, data)
    assert bp.main([str(src)]) == 0
    html = (tmp_path / "裁决单.html").read_text(encoding="utf-8")
    assert 'if (d.kind === "confirmation") head.append(el("span",{class:"tag confirm",text:"请确认"}))' in html


# ---- HTML：内嵌 JSON 的 \uXXXX 转义还原后再找原文 ----

_HTML_TABLE = (
    '<script type="application/json" id="table">\n'
    '{\n'
    '  "rows": [\n'
    '    {\n'
    '      "id": "A",\n'
    '      "note": "伤害 \\u003c 10 \\u0026 速度 \\u003e 3",\n'
    '      "tail": "上一格\\u000a换行"\n'
    '    },\n'
    '    {\n'
    '      "note": "第二条"\n'
    '    }\n'
    '  ]\n'
    '}\n'
    '</script>\n'
)


def test_html_quote_is_checked_after_unescaping_json(tmp_path):
    """以前 .html 不在可核对的后缀里，引到它的原文一律算「跳过」；被转义成 \\u003c 的 < > & 也对不上。"""
    root = _repo(tmp_path, {"docs/表.html": _HTML_TABLE})
    warnings, c = bp.check_quotes(_quote_sheet(["表.html:6", "伤害 < 10 & 速度 > 3"],
                                               ["docs/表.html:10", "第二条"]), root)
    # 第二条在第 10 行：第 7 行那格里还原出的换行不会把后面的行号往后挪
    assert warnings == [] and c["ok"] == 2 and c["skipped"] == 0


def test_html_quote_with_wrong_line_is_reported_not_skipped(tmp_path):
    root = _repo(tmp_path, {"表.html": _HTML_TABLE})
    warnings, c = bp.check_quotes(_quote_sheet(["表.html:3", "伤害 < 10 & 速度 > 3"]), root)
    assert c["bad"] == 1 and c["skipped"] == 0 and "第 6 行" in warnings[0]


def test_unescape_json_u_only_touches_real_u_escapes():
    u = bp._unescape_json_u
    assert u(r"a \u003c b \u0026 c") == "a < b & c"
    assert u(r"\ud83d\ude00 \u0041\ud83d\ude00") == "\U0001F600 A\U0001F600"   # 代理对合成一个字符
    assert u(r"\\u003c") == r"\\u003c"            # 反斜杠成对：字面的反斜杠加 u003c
    assert u(r"\\\u003c") == "\\\\<"              # 一对字面反斜杠，后面才是转义
    assert u(r"\ud83d 落单") == r"\ud83d 落单"     # 落单的代理项不是合法字符
    assert u(r"\n \" \t") == r"\n \" \t"          # 别的 JSON 转义不碰


def test_file_name_inside_a_url_is_not_a_repo_file(tmp_path):
    """网页出处（多半以 .html 结尾）和飞书页一样不核：html 成了可核对的后缀之后，
    不能让每条引网页的出处都报「在仓库里找不到」。仓库里有同名文件也不拿它顶替。"""
    root = _repo(tmp_path, {"docs/index.html": "仓库里的另一句\n"})
    warnings, c = bp.check_quotes(_quote_sheet(["https://example.com/guide/index.html 第 3 节", "网页上的一句"],
                                               ["官方文档 https://example.com/README.md", "网页上的另一句"]), root)
    assert warnings == [] and c["skipped"] == 2


# ---- 盲选：每张单抽几道裁决题，倾向先藏着，用户选完才显示 ----

def _scenario(**then):
    return {"when": "玩家按数字键 3。", "then": then or {"A": "没反应。", "B": "换成背包第三格的物品。"}}


def _many_rulings(n, with_scenario=True):
    """n 道裁决题的单：一组，题号 Q1…Qn。"""
    data = _load()
    base = data["groups"][0]["items"][0]
    items = []
    for i in range(1, n + 1):
        d = copy.deepcopy(base)
        d["id"] = "Q%d" % i
        d.pop("scenario", None)
        if with_scenario:
            d["scenario"] = _scenario()
        items.append(d)
    data["groups"] = [{"id": "g", "title": "组", "items": items}]
    return data


def test_blind_pick_is_three_rulings_and_stable():
    """抽谁由脚本按日期和题号定：出单的人不挑，同一张单每次重建抽到的都一样。"""
    data = _many_rulings(9)
    picked = bp.pick_blind(data)
    assert len(picked) == 3 and len(set(picked)) == 3
    assert set(picked) <= {"Q%d" % i for i in range(1, 10)}
    assert bp.pick_blind(copy.deepcopy(data)) == picked
    # 换一张单（日期不同）不该总抽到同样的题号：十个日期里至少出现两种抽法
    seen = set()
    for day in range(10, 20):
        other = copy.deepcopy(data)
        other["page"]["date"] = "2026-09-%d" % day
        seen.add(tuple(sorted(bp.pick_blind(other))))
    assert len(seen) > 1


def test_blind_pick_skips_confirmations_and_takes_all_when_few():
    data = _load()                      # 3 道裁决题 + 1 道确认题
    assert sorted(bp.pick_blind(data)) == ["E1", "E2", "F1"]
    data["page"]["blind"] = 1
    assert len(bp.pick_blind(data)) == 1
    data["page"]["blind"] = 0
    assert bp.pick_blind(data) == []


@pytest.mark.parametrize("value", [-1, 1.5, "3", True, None])
def test_page_blind_must_be_a_non_negative_integer(value):
    data = _load()
    data["page"]["blind"] = value
    errors, _ = bp.validate(data)
    assert any("page.blind" in e for e in errors), errors


def test_picked_question_without_scenario_is_an_error_naming_the_ids():
    data = _many_rulings(2, with_scenario=False)
    errors, _ = bp.validate(data)
    hit = [e for e in errors if "scenario" in e]
    assert hit and "Q1" in hit[0] and "Q2" in hit[0], errors
    data["page"]["blind"] = 0           # 关掉盲选就不要求了
    assert bp.validate(data)[0] == []


@pytest.mark.parametrize("scenario, needle", [
    ("玩家按数字键 3", "scenario 要是"),
    ({"when": "", "then": {"A": "x", "B": "y"}}, "scenario 要是"),
    ({"when": "玩家按数字键 3。", "then": {"A": "x"}}, "至少两个选项"),
    ({"when": "玩家按数字键 3。", "then": {"A": "x", "Z": "y"}}, "不是这题的选项键"),
    ({"when": "玩家按数字键 3。", "then": {"A": "x", "B": ""}}, "scenario 要是"),
])
def test_scenario_shape_is_checked_even_when_not_picked(scenario, needle):
    data = _many_rulings(1)
    data["page"]["blind"] = 0
    data["groups"][0]["items"][0]["scenario"] = scenario
    errors, _ = bp.validate(data)
    assert any(needle in e for e in errors), errors


def test_scenario_over_100_chars_only_warns():
    data = _many_rulings(1)
    data["groups"][0]["items"][0]["scenario"] = {"when": "情" * 60, "then": {"A": "甲" * 30, "B": "乙" * 30}}
    errors, warnings = bp.validate(data)
    assert errors == []
    assert any("100 字" in w and "Q1" in w for w in warnings), warnings


def test_blind_question_leaking_the_tendency_warns():
    """盲选题先选的时候看得到标题、ctx、选项的规则句；这些地方写了倾向，藏标记就白藏。"""
    data = _many_rulings(1)
    item = data["groups"][0]["items"][0]
    assert bp.validate(data)[1] == []                       # 样例本身不漏
    item["ctx"] += "我建议认代码。"
    item["opts"][0][2] = "装备栏两格。推荐，因为已经能跑。"     # 理由没按「倾向它：」写，页面切不开
    _, warnings = bp.validate(data)
    assert any("Q1" in w and "ctx" in w for w in warnings), warnings
    assert any("Q1" in w and "倾向它：" in w for w in warnings), warnings
    data["page"]["blind"] = 0                               # 不盲选的题不查这个
    assert bp.validate(data)[1] == []


def test_render_marks_only_picked_questions_with_a_shuffled_order(tmp_path):
    data = _many_rulings(9)
    before = copy.deepcopy(data)
    picked = bp.pick_blind(data)
    src = _write(tmp_path, data)
    assert bp.main([str(src)]) == 0
    assert json.loads(src.read_text(encoding="utf-8")) == before, "真值文件不该被改"
    html = (tmp_path / "裁决单.html").read_text(encoding="utf-8")
    assert html.count('"blindOrder"') == 3
    injected = json.loads(html.split("const GROUPS = ", 1)[1].split(";\nconst OUTSIDE", 1)[0])
    for d in injected[0]["items"]:
        if d["id"] in picked:
            assert sorted(d["blindOrder"]) == ["A", "B"]
        else:
            assert "blindOrder" not in d


def test_blind_order_is_shuffled_and_puts_options_without_an_outcome_last():
    """现有的单里倾向项多半排第一个：不打乱，闭着眼选第一个也算「和倾向一致」。"""
    orders = set()
    for i in range(40):
        item = {"id": "Q%d" % i, "opts": [["A", "a", ""], ["B", "b", ""], ["C", "另定，在备注里写", ""]],
                "scenario": _scenario()}
        order = bp.blind_order("2026-09-22", item)
        assert sorted(order) == ["A", "B", "C"] and order[-1] == "C"
        orders.add(tuple(order))
    assert orders == {("A", "B", "C"), ("B", "A", "C")}


def test_main_reports_picked_ids_and_template_has_the_blind_hooks(tmp_path, capsys):
    """只证明钩子进了页面；点「定了」之前真的看不到倾向，要在浏览器里看。"""
    src = _write(tmp_path, _load())
    assert bp.main([str(src)]) == 0
    out = capsys.readouterr().out
    assert "盲选" in out and all(i in out for i in ("E1", "E2", "F1"))
    html = (tmp_path / "裁决单.html").read_text(encoding="utf-8")
    for hook in ("定了，看倾向", "blindOpen(d)", "first:{...state.first}", "blind:[...BLIND]"):
        assert hook in html, hook


def test_old_result_without_blind_record_rebuilds_without_blind(tmp_path, capsys):
    """落地后要回填 page.status 重建页面：盲选功能之前选完的单，不能因为没写 scenario 就建不出来。"""
    data = _many_rulings(4, with_scenario=False)
    src = _write(tmp_path, data)
    (tmp_path / ("裁决结果-%s.json" % data["page"]["date"])).write_text(
        json.dumps({"date": data["page"]["date"], "choices": {"Q1": "A"}, "notes": {}, "done": True}), encoding="utf-8")
    assert bp.main([str(src)]) == 0
    assert "按不盲选重建" in capsys.readouterr().out
    assert '"blindOrder"' not in (tmp_path / "裁决单.html").read_text(encoding="utf-8")
    # 结果里有盲选记录的（新单），重建时照样盲选，缺 scenario 照样拦
    (tmp_path / ("裁决结果-%s.json" % data["page"]["date"])).write_text(
        json.dumps({"date": data["page"]["date"], "choices": {}, "notes": {}, "first": {}, "blind": ["Q1"],
                    "done": False}), encoding="utf-8")
    assert bp.main([str(src)]) == 1
    assert "scenario" in capsys.readouterr().err


# ---- 盲选题先选时不显示选项字母：看得到的文字里按字母指选项，只提醒，脚本不替出单的人改写 ----

def _blind_one():
    data = _many_rulings(1)
    return data, data["groups"][0]["items"][0]


def _letter_warnings(data):
    return [w for w in bp.validate(data)[1] if "短标签" in w]


def _injected(tmp_path):
    html = (tmp_path / "裁决单.html").read_text(encoding="utf-8")
    return json.loads(html.split("const GROUPS = ", 1)[1].split(";\nconst OUTSIDE", 1)[0])


def test_page_text_is_never_rewritten(tmp_path):
    """试过出页时自动把「选 A」换成短标签：它把「A 项目」换成了「「甲」目」，把「E2 选 A」换成了本题的标签。
    页面只照真值显示，抽中的题多一个 blindOrder，别的一个字不动。"""
    data = _many_rulings(2)
    data["page"]["blind"] = 1
    src = _write(tmp_path, data)
    assert bp.main([str(src)]) == 0
    for shown, written in zip(_injected(tmp_path)[0]["items"], data["groups"][0]["items"]):
        shown.pop("blindOrder", None)
        assert shown == written


def test_truth_file_cannot_carry_its_own_blind_order(tmp_path):
    """blindOrder 只由脚本给抽中的题生成：真值文件里自己写一个会绕过抽题，写错键整页一张题卡都出不来。"""
    data = _many_rulings(2)
    data["page"]["blind"] = 0
    data["groups"][0]["items"][0]["blindOrder"] = ["Z"]
    src = _write(tmp_path, data)
    assert bp.main([str(src)]) == 0
    assert '"blindOrder"' not in (tmp_path / "裁决单.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("field, text, snippet", [
    ("ctx", "两边直接冲突，选 A 就要改规则。", "选 A"),
    ("ctx", "A 项要返工，方案 B 省事。", "A 项"),
    ("title", "装备栏要不要单独做（选 A 还是选 B）", "选 A"),
    ("when", "玩家选了 A 之后按数字键 3。", "选了 A"),
    ("then", "同 A。", "同 A"),
])
def test_blind_question_text_naming_an_option_by_letter_warns(field, text, snippet):
    data, item = _blind_one()
    if field == "when":
        item["scenario"]["when"] = text
    elif field == "then":
        item["scenario"]["then"]["B"] = text
    else:
        item[field] = text
    hits = _letter_warnings(data)
    assert len(hits) == 1 and "Q1" in hits[0] and snippet in hits[0], hits
    data["page"]["blind"] = 0
    assert _letter_warnings(data) == []


def test_blind_option_text_naming_a_sibling_by_letter_warns():
    """「同 A，但…」「在 A 的基础上」：选项的标签和说明里，单独一个选项字母几乎都是在指选项。"""
    data, item = _blind_one()
    item["opts"][1][2] = "同 A，但要多按一次确认。"
    hits = _letter_warnings(data)
    assert len(hits) == 1 and "Q1" in hits[0] and "同 A" in hits[0], hits
    data["page"]["blind"] = 0
    assert _letter_warnings(data) == []


def test_letters_that_are_not_references_or_not_yet_visible_do_not_warn():
    data, item = _blind_one()
    # 背景里拿字母当名字很常见，单独的字母不查；「A 项目」「B 案例」「筛选 A 类」也不是在指选项
    item["ctx"] += "例：A 开过的箱子 B 还能再开一次；A 项目和 B 案例都算，先筛选 A 类物品。"
    # 牵连点「定了」之前不显示（它总是先写倾向项，照顺序猜就能猜中），点了以后字母也回来了
    item["consequence"] = "选 A 要改物品规则；排期紧的话先照 A 做。"
    tend = next(o for o in item["opts"] if len(o) > 3 and o[3])
    tend[2] = tend[2].split("倾向它：")[0] + "倾向它：比 B 少一轮返工。"     # 理由也是点了才显示
    assert _letter_warnings(data) == []


def test_letter_reference_to_a_blind_question_from_elsewhere_warns():
    """别的题、分组说明按「题号＋字母」提到盲选题的选项：那题先选时没有字母，提醒出单的人改成短标签。"""
    data = _many_rulings(2)
    assert bp.validate(data)[1] == []
    data["groups"][0]["note"] = "先拍 Q1：Q2 只在 Q1 选 A 时才有意义。"
    data["groups"][0]["items"][1]["title"] += "（Q1＝B 时）"
    _, warnings = bp.validate(data)
    hits = [w for w in warnings if "Q1" in w and "短标签" in w]
    assert len(hits) == 2 and any("Q1 选 A" in w for w in hits) and any("Q1＝B" in w for w in hits), warnings
    data["page"]["blind"] = 0
    assert bp.validate(data)[1] == []


def test_reason_mark_tolerates_a_space_before_the_colon():
    """「倾向它 ：」多打一个空格，页面要照样把理由藏住：Python 和模板里是同一个写法。"""
    data, item = _blind_one()
    tend = next(o for o in item["opts"] if len(o) > 3 and o[3])
    tend[2] = "装备栏两格，数字键 1、2 选格。倾向它 ：已经能跑。"
    assert not [w for w in bp.validate(data)[1] if "倾向它" in w]
    assert r"/倾向它\s*[：:]/" in bp.DEFAULT_TEMPLATE.read_text(encoding="utf-8")


# ---- 盲选的例子：每个实质选项都要有结果，结果不能一样 ----

def test_scenario_must_cover_every_real_option():
    """三个实质选项只写了两个结果：没结果的那项排在最后、少一行「这时」，一眼就看得出它不一样。"""
    data, item = _blind_one()
    item["opts"].append(["C", "混合方案", "装备栏两格，背包前两格也当快捷栏。"])
    errors, _ = bp.validate(data)
    assert any("Q1" in e and "scenario" in e and "C" in e for e in errors), errors
    item["opts"][2][1] = "另定，在备注里写"                  # 「另定」这类不用写
    assert bp.validate(data)[0] == []
    item["opts"][2][1] = "有别的做法，备注写清"
    item["note_required"] = ["C"]                            # 要在备注里写清的选项也不用写
    assert bp.validate(data)[0] == []


def test_scenario_with_identical_outcomes_is_an_error():
    data, item = _blind_one()
    item["scenario"]["then"] = {"A": "没反应。", "B": "没反应。"}
    errors, _ = bp.validate(data)
    assert any("Q1" in e and "一样" in e for e in errors), errors


# ---- 格式错的单：照常报错，不能在盲选检查里崩掉 ----

@pytest.mark.parametrize("mutate", [
    lambda d: d.__setitem__("groups", 1),
    lambda d: d["groups"][0].__setitem__("items", 2),
    lambda d: d["page"].__setitem__("intro", 3),
    lambda d: d["groups"][0]["items"][0].__setitem__("opts", 3),
    lambda d: d["groups"][0]["items"][0]["opts"][0].__setitem__(0, []),
    lambda d: d["groups"][0]["items"][0].__setitem__("scenario", {"when": "x", "then": 3}),
], ids=["groups", "items", "intro", "opts", "option-key", "scenario-then"])
def test_malformed_sheet_is_reported_not_crashed(mutate):
    data = _load()
    mutate(data)
    errors, _ = bp.validate(data)
    assert errors


# ---- 重建：交付之后盲选哪几题就定了，照结果文件里记的来 ----

def _result_file(tmp_path, data, **body):
    path = tmp_path / ("裁决结果-%s.json" % data["page"]["date"])
    path.write_text(json.dumps({"date": data["page"]["date"], "notes": {}, **body}, ensure_ascii=False), encoding="utf-8")
    return path


def test_rebuild_keeps_the_blind_set_recorded_in_the_result(tmp_path, capsys):
    """重建时重抽，题目增删过就会抽到别的题：用户已经看过倾向的题成了盲选题，读数就脏了。"""
    data = _many_rulings(6)
    other = next(i for i in ("Q%d" % n for n in range(1, 7)) if i not in bp.pick_blind(data))
    src = _write(tmp_path, data)
    _result_file(tmp_path, data, choices={other: "A"}, first={other: "A"}, blind=[other, "Q99"], done=True)
    assert bp.main([str(src)]) == 0
    assert other in capsys.readouterr().out
    assert [d["id"] for d in _injected(tmp_path)[0]["items"] if "blindOrder" in d] == [other]


def test_rebuild_after_a_non_blind_result_stays_non_blind(tmp_path):
    """旧单按不盲选重建以后，用户在新页面上再下载一次，结果里就有了 "blind": []：下一次重建还得是不盲选。"""
    data = _many_rulings(4, with_scenario=False)
    src = _write(tmp_path, data)
    _result_file(tmp_path, data, choices={"Q1": "A"}, first={}, blind=[], done=True)
    assert bp.main([str(src)]) == 0
    assert '"blindOrder"' not in (tmp_path / "裁决单.html").read_text(encoding="utf-8")


def test_explicit_zero_wins_over_a_recorded_blind_set(tmp_path):
    data = _many_rulings(4)
    data["page"]["blind"] = 0
    src = _write(tmp_path, data)
    _result_file(tmp_path, data, choices={"Q1": "A"}, first={"Q1": "A"}, blind=["Q1"], done=True)
    assert bp.main([str(src)]) == 0
    assert '"blindOrder"' not in (tmp_path / "裁决单.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("body", [
    {},
    {"choices": {"X9": "A"}},
    {"choices": {"Q1": "A"}, "date": "2020-01-01"},
], ids=["empty", "other-ids", "other-date"])
def test_a_file_that_is_not_this_sheets_result_does_not_turn_blind_off(tmp_path, capsys, body):
    data = _many_rulings(4, with_scenario=False)
    src = _write(tmp_path, data)
    (tmp_path / ("裁决结果-%s.json" % data["page"]["date"])).write_text(json.dumps(body), encoding="utf-8")
    assert bp.main([str(src)]) == 1                         # 照常抽题，缺 scenario 照常拦
    err = capsys.readouterr().err
    assert "scenario" in err and "对不上" in err


def test_last_line_is_about_quotes_even_when_there_are_none(tmp_path, capsys):
    data = _many_rulings(1)
    data["groups"][0]["items"][0]["quotes"] = []
    src = _write(tmp_path, data)
    assert bp.main([str(src)]) == 0
    assert capsys.readouterr().out.strip().splitlines()[-1].startswith("引文核对：")


def test_example_sheet_builds_without_any_warning(tmp_path, capsys):
    """样例是出单的人照着抄的：它自己不能带着提醒。"""
    src = _write(tmp_path, _load())
    assert bp.main([str(src)]) == 0
    assert "提醒" not in capsys.readouterr().err


# ---- 第二轮复核后补的 ----

def test_note_required_holding_something_that_is_not_a_key_is_reported_not_crashed():
    data, item = _blind_one()
    item["note_required"] = [{}]
    errors, _ = bp.validate(data)
    assert any("note_required" in e for e in errors), errors


def test_question_with_an_unhashable_id_is_reported_even_when_a_result_file_exists(tmp_path, capsys):
    data = _many_rulings(2)
    data["groups"][0]["items"][0]["id"] = []
    src = _write(tmp_path, data)
    _result_file(tmp_path, data, choices={"Q2": "A"}, first={}, blind=[], done=True)
    assert bp.main([str(src)]) == 1
    assert "校验不过" in capsys.readouterr().err


def test_rebuild_after_a_question_was_removed_does_not_draw_a_replacement(tmp_path, capsys):
    """用户交回之后删掉一道题再重建：结果里那道题对不上了，但这份结果还是这张单的。
    不能因此重抽：重抽会把他看着倾向答过的题换成盲选题。"""
    data = _many_rulings(4)
    data["page"]["blind"] = 1
    gone = bp.pick_blind(data)[0]
    src = _write(tmp_path, data)
    _result_file(tmp_path, data, choices={"Q%d" % n: "A" for n in range(1, 5)}, first={gone: "A"}, blind=[gone],
                 done=True)
    data["groups"][0]["items"] = [d for d in data["groups"][0]["items"] if d["id"] != gone]
    src.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert bp.main([str(src)]) == 0
    io = capsys.readouterr()
    assert gone in io.err and "不在这张单上" in io.err
    assert '"blindOrder"' not in (tmp_path / "裁决单.html").read_text(encoding="utf-8")
