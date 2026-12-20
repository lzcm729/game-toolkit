# -*- coding: utf-8 -*-
"""blind_stats.py：把一个目录下各张裁决单的盲选结果汇总成读数。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import blind_stats as bs  # noqa: E402

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "裁决单.example.json"


def _sheet(folder: Path, title="背包与战斗规则裁决单", date="2026-09-22"):
    """样例单：E1、E2、F1 是裁决题（倾向都是 A），F2 是确认题。"""
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["page"]["title"], data["page"]["date"] = title, date
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "裁决单.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _result(folder: Path, choices, date="2026-09-22", updated="2026-09-22T10:00:00.000Z", **blind):
    body = {"date": date, "choices": choices, "notes": {}, "done": True, "updatedAt": updated}
    body.update(blind)
    (folder / ("裁决结果-%s.json" % date)).write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")


def test_blind_and_shown_questions_are_counted_separately(tmp_path, capsys):
    _sheet(tmp_path / "评审一")
    _result(tmp_path / "评审一", {"E1": "A", "E2": "A", "F1": "A", "F2": "A"},
            blind=["E1", "E2"], first={"E1": "A", "E2": "B"})
    assert bs.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "盲选题 2 道（1 张单）" in out
    assert "先选就是倾向：1 道（50%），其中看过倾向后改掉 0 道" in out
    assert "先选不是倾向：1 道，看过倾向后改成倾向 1 道、没改成倾向 0 道" in out
    assert "同一批单里没盲选的裁决题：1 道，选了倾向 1 道（100%）" in out   # F1；确认题 F2 不算


def test_sheets_without_blind_questions_are_the_baseline(tmp_path, capsys):
    _sheet(tmp_path / "旧单", title="上个月的单", date="2026-08-30")
    _result(tmp_path / "旧单", {"E1": "B", "E2": "A", "F1": "A"}, date="2026-08-30")
    assert bs.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "还没有盲选题的结果" in out
    assert "没盲选的单：1 张，裁决题 3 道，选了倾向 2 道（67%）" in out


def test_first_pick_outside_the_recorded_blind_set_is_not_counted(tmp_path, capsys):
    """关掉盲选重建过的单：结果里 blind 是空的，浏览器里留下的旧 first 不算盲选。"""
    _sheet(tmp_path / "评审一")
    _result(tmp_path / "评审一", {"E1": "A", "E2": "A", "F1": "A"}, blind=[], first={"E1": "B"})
    assert bs.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "还没有盲选题的结果" in out
    assert "没盲选的单：1 张，裁决题 3 道，选了倾向 3 道（100%）" in out


def test_copies_of_one_sheet_count_once_and_the_latest_result_wins(tmp_path, capsys):
    """工作区副本、重新下载的结果：同一张单（标题＋日期）只算 updatedAt 最新的那份。"""
    for name, updated, first in (("主目录", "2026-09-22T12:00:00.000Z", {"E1": "B"}),
                                 ("副本", "2026-09-22T09:00:00.000Z", {"E1": "A"})):
        _sheet(tmp_path / name)
        _result(tmp_path / name, {"E1": "B"}, updated=updated, blind=["E1"], first=first)
    assert bs.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "盲选题 1 道（1 张单）" in out
    assert "先选不是倾向：1 道，看过倾向后改成倾向 0 道、没改成倾向 1 道" in out


def test_a_submitted_result_beats_a_later_draft(tmp_path, capsys):
    """交过之后又打开页面点了「下载结果文件」的草稿（done 是 false）更新，但算数的是交的那份。"""
    _sheet(tmp_path / "主目录")
    _result(tmp_path / "主目录", {"E1": "A"}, updated="2026-09-22T09:00:00.000Z", blind=["E1"], first={"E1": "A"})
    _sheet(tmp_path / "副本")
    _result(tmp_path / "副本", {"E1": "B"}, updated="2026-09-22T12:00:00.000Z", blind=["E1"], first={"E1": "B"},
            done=False)
    assert bs.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "盲选题 1 道（1 张单）" in out
    assert "先选就是倾向：1 道（100%）" in out


def test_unconfirmed_blind_choice_and_hidden_folders_are_left_out(tmp_path, capsys):
    _sheet(tmp_path / "评审一")
    _result(tmp_path / "评审一", {"E1": "A", "E2": "A"}, blind=["E1", "E2"], first={"E1": "A"})
    _sheet(tmp_path / ".cache" / "评审二", title="另一张", date="2026-09-23")
    _result(tmp_path / ".cache" / "评审二", {"E1": "B"}, date="2026-09-23", blind=["E1"], first={"E1": "B"})
    assert bs.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "盲选题 1 道（1 张单）" in out
    assert "没点「定了」的盲选题 1 道" in out


def test_shown_questions_only_count_on_sheets_with_a_counted_blind_question(tmp_path, capsys):
    """抽了盲选题却一道都没点「定了」的单：它的明示题既不是「同一批」的对照，也不是没盲选的旧单。"""
    _sheet(tmp_path / "评审一")
    _result(tmp_path / "评审一", {"E1": "A", "E2": "A", "F1": "A"}, blind=["E1"], first={})
    assert bs.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "还没有盲选题的结果" in out
    assert "没点「定了」的盲选题 1 道" in out
    assert "同一批单里" not in out and "没盲选的单" not in out


def test_result_without_a_matching_sheet_is_reported_not_guessed(tmp_path, capsys):
    (tmp_path / "孤儿").mkdir()
    _result(tmp_path / "孤儿", {"E1": "A"}, blind=["E1"], first={"E1": "A"})
    assert bs.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "1 份结果对不上，没算" in out and "还没有盲选题的结果" in out


def test_result_that_only_half_matches_the_sheet_is_left_out_with_the_reason(tmp_path, capsys):
    """同目录里放着别的单的结果：题号凑巧对上几个也不算。日期不同、有单上没有的题号、先选了不存在的选项，
    都当成对不上，写明原因。"""
    cases = (("日期", dict(choices={"E1": "A"}, date="2026-09-23", blind=["E1"], first={"E1": "A"})),
             ("Z9", dict(choices={"E1": "A", "Z9": "A"}, blind=["E1"], first={"E1": "A"})),
             ("Q", dict(choices={"E1": "A"}, blind=["E1"], first={"E1": "Q"})),
             ("first", dict(choices={"E1": "A"}, blind=["E1"], first=["E1"])),
             ("choices", dict(choices=["E1"], blind=["E1"], first={"E1": "A"})))
    for i, (word, kwargs) in enumerate(cases):
        folder = tmp_path / ("评审%d" % i)
        _sheet(folder)
        _result(folder, kwargs.pop("choices"), **kwargs)
        assert bs.main([str(folder)]) == 0, word
        out = capsys.readouterr().out
        assert "1 份结果对不上，没算" in out and word in out, (word, out)
        assert "还没有盲选题的结果" in out


def test_pasted_text_saved_next_to_the_sheet_is_counted(tmp_path, capsys):
    """用户是把结果文字贴回来的：存成 裁决结果-<日期>.txt 放在单旁边，照样进累计。"""
    _sheet(tmp_path / "评审一")
    (tmp_path / "评审一" / "裁决结果-2026-09-22.txt").write_text(
        "【背包与装备栏】\nE1 装备栏要不要单独做：A（做两格装备栏）\n    盲选：先选 B\n"
        "E2 坏了的工具：A（留在背包里）\n", encoding="utf-8")
    assert bs.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "盲选题 1 道（1 张单）" in out
    assert "先选不是倾向：1 道，看过倾向后改成倾向 1 道、没改成倾向 0 道" in out
    assert "同一批单里没盲选的裁决题：1 道" in out


def test_pasted_text_that_cannot_be_read_is_left_out(tmp_path, capsys):
    _sheet(tmp_path / "评审一")
    (tmp_path / "评审一" / "裁决结果-2026-09-22.txt").write_text(
        "【背包与装备栏】\nE1 装备栏要不要单独做：A（做两格装备栏）\n    盲选：先选了 B 吧\n", encoding="utf-8")
    assert bs.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "1 份结果对不上，没算" in out and "还没有盲选题的结果" in out


def test_two_different_sheets_with_the_same_title_and_date_both_count(tmp_path, capsys):
    """不同目录里标题和日期凑巧一样、题目不一样的两张单是两张单，不能只留一张。"""
    _sheet(tmp_path / "评审一")
    _result(tmp_path / "评审一", {"E1": "A"}, blind=["E1"], first={"E1": "A"})
    _sheet(tmp_path / "评审二")
    sheet = tmp_path / "评审二" / "裁决单.json"
    data = json.loads(sheet.read_text(encoding="utf-8"))
    for group in data["groups"]:
        for item in group["items"]:
            item["id"] = "X" + item["id"]
    sheet.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    _result(tmp_path / "评审二", {"XE1": "B"}, blind=["XE1"], first={"XE1": "B"})
    assert bs.main([str(tmp_path)]) == 0
    assert "盲选题 2 道（2 张单）" in capsys.readouterr().out


# ---- 第二轮复核后补的：草稿、空提交、缺日期的结果、试了几张单 ----

def test_a_blind_draft_is_not_counted_until_it_is_submitted(tmp_path, capsys):
    """带盲选题、还没点「我选好了」的草稿：他可能刚点完「定了」、理由还没看完，这时算就成了「看过没改」。
    不算，另报有几张。"""
    _sheet(tmp_path / "评审一")
    _result(tmp_path / "评审一", {"E1": "B", "F1": "A"}, blind=["E1"], first={"E1": "B"}, done=False)
    assert bs.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "还没有盲选题的结果" in out and "同一批单里" not in out and "没盲选的单" not in out
    assert "还没点「我选好了」的盲选草稿：1 张" in out


def test_a_draft_of_a_sheet_that_was_also_submitted_is_not_reported_as_a_draft(tmp_path, capsys):
    _sheet(tmp_path / "主目录")
    _result(tmp_path / "主目录", {"E1": "A"}, blind=["E1"], first={"E1": "A"})
    _sheet(tmp_path / "副本")
    _result(tmp_path / "副本", {"E1": "B"}, updated="2026-09-22T12:00:00.000Z", blind=["E1"], first={"E1": "B"},
            done=False)
    assert bs.main([str(tmp_path)]) == 0
    assert "草稿" not in capsys.readouterr().out


def test_an_old_draft_without_blind_questions_still_counts_as_baseline(tmp_path, capsys):
    """盲选功能之前的结果很多没点「我选好了」就读回了：基线照旧算它们。"""
    _sheet(tmp_path / "旧单", title="上个月的单", date="2026-08-30")
    _result(tmp_path / "旧单", {"E1": "B", "E2": "A", "F1": "A"}, date="2026-08-30", done=False)
    assert bs.main([str(tmp_path)]) == 0
    assert "没盲选的单：1 张，裁决题 3 道，选了倾向 2 道（67%）" in capsys.readouterr().out


def test_a_submission_with_nothing_chosen_does_not_replace_a_real_result(tmp_path, capsys):
    """同目录里一份什么都没选就交了的结果文件，不能把贴回来的那份有内容的文字挤掉。"""
    _sheet(tmp_path / "评审一")
    (tmp_path / "评审一" / "裁决结果-2026-09-22.txt").write_text(
        "【背包与装备栏】\nE1 装备栏要不要单独做：A（做两格装备栏）\n    盲选：先选 B\n", encoding="utf-8")
    _result(tmp_path / "评审一", {}, blind=["E1"], first={})
    assert bs.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "盲选题 1 道（1 张单）" in out


def test_result_file_without_a_date_is_matched_by_the_date_in_its_name(tmp_path, capsys):
    """同目录两张单题号一样、倾向相反，结果文件里没写 date：按文件名里的日期配，不是碰到哪张算哪张。
    浏览器重复下载加的「 (1)」不算日期的一部分。"""
    folder = tmp_path / "评审一"
    _sheet(folder)
    other = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    other["page"]["date"] = "2026-09-22b"
    for group in other["groups"]:
        for item in group["items"]:
            if item.get("kind", "ruling") == "ruling":   # 倾向标记挪到 B 上
                for opt in item["opts"]:
                    del opt[3:]
                item["opts"][1].append(True)
    (folder / "A-另一张单.json").write_text(json.dumps(other, ensure_ascii=False), encoding="utf-8")
    body = {"choices": {"E1": "A"}, "notes": {}, "done": True, "blind": ["E1"], "first": {"E1": "A"}}
    (folder / "裁决结果-2026-09-22 (1).json").write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    assert bs.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "先选就是倾向：1 道（100%）" in out, out


def test_sheets_handed_back_with_blind_questions_are_counted_even_without_a_blind_answer(tmp_path, capsys):
    """「试了几张单」数的是交回的、带盲选题的单，一道盲选题都没点「定了」的也算试过一张。"""
    for i in range(3):
        folder = tmp_path / ("评审%d" % i)
        _sheet(folder, title="第 %d 张" % i)
        _result(folder, {"F1": "A"}, blind=["E1"], first={})
    assert bs.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "还没有盲选题的结果" in out
    assert "交回的带盲选题的单：3 张" in out


def test_result_file_carrying_the_text_parsers_own_fields_does_not_stop_the_run(tmp_path, capsys):
    _sheet(tmp_path / "评审一")
    _result(tmp_path / "评审一", {"E1": "A"}, blind=["E1"], first={"E1": "A"}, unread=[{}], blind_unread=[1])
    assert bs.main([str(tmp_path)]) == 0
    assert "盲选题 1 道（1 张单）" in capsys.readouterr().out
