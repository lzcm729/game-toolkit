# -*- coding: utf-8 -*-
"""read_rulings.py：把 裁决单.json 和 裁决结果 按 id 对上，出复述表骨架。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import read_rulings as rr  # noqa: E402

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "裁决单.example.json"


def _page(tmp_path):
    p = tmp_path / "裁决单.json"
    p.write_text(EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    return p


def _result(tmp_path, choices, notes=None, done=True, date="2026-09-22"):
    p = tmp_path / "裁决结果.json"
    p.write_text(json.dumps({"date": date, "choices": choices, "notes": notes or {}, "done": done},
                            ensure_ascii=False), encoding="utf-8")
    return p


def test_table_marks_recommended_and_notes(tmp_path, capsys):
    page = _page(tmp_path)
    res = _result(tmp_path, {"E1": "A", "E2": "B"}, {"E2": "18 格\n理由：先试试"})
    assert rr.main([str(page), str(res)]) == 0
    out = capsys.readouterr().out
    assert "| E1 |" in out and "| 是 |" in out          # E1 选的是倾向
    assert "| E2 |" in out and "| 否 |" in out          # E2 选的不是倾向
    assert "18 格 / 理由：先试试" in out               # 备注压成一行
    assert "未选：F2, F1" in out                        # 没选的按单上顺序列出来
    assert "我理解为" in out and "我读成" in out         # 提醒要复述的两类


def test_all_recommended_still_demands_table(tmp_path, capsys):
    page = _page(tmp_path)
    res = _result(tmp_path, {"E1": "A", "E2": "A", "F1": "A", "F2": "A"})
    assert rr.main([str(page), str(res)]) == 0
    assert "这不是跳过复述的理由" in capsys.readouterr().out


def test_unknown_id_means_wrong_file(tmp_path, capsys):
    page = _page(tmp_path)
    res = _result(tmp_path, {"Z9": "A"})
    assert rr.main([str(page), str(res)]) == 1
    assert "Z9" in capsys.readouterr().err


def test_date_mismatch_is_rejected(tmp_path, capsys):
    page = _page(tmp_path)
    res = _result(tmp_path, {"E1": "A"}, date="2026-01-01")
    assert rr.main([str(page), str(res)]) == 1
    assert "date" in capsys.readouterr().err


def test_unknown_option_key_is_rejected(tmp_path, capsys):
    page = _page(tmp_path)
    res = _result(tmp_path, {"E1": "Q"})
    assert rr.main([str(page), str(res)]) == 1


def test_pasted_text_fallback(tmp_path, capsys):
    page = _page(tmp_path)
    text = tmp_path / "贴回来的.txt"
    text.write_text("【背包与装备栏】\nE1 装备栏要不要单独做：A（做两格装备栏）\nE2 背包多少格（E1＝A 时）：B（另定）\n"
                    "    备注：18 格\n【战斗】\nF1 倒地后能不能被队友拉起：（未选）\n", encoding="utf-8")
    assert rr.main([str(page), "--text", str(text)]) == 0
    out = capsys.readouterr().out
    assert "| E1 |" in out and "| E2 |" in out and "18 格" in out and "未选：F2, F1" in out
    assert "未知（贴回的文字）" in out


def test_pasted_text_label_with_nested_parens(tmp_path, capsys):
    """选项标签自己带全角括号时，行尾是两层括号，照样认出选了哪项。"""
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["groups"][0]["items"][0]["opts"][0][1] = "做两格装备栏（第 1 轮的乙）"
    page = tmp_path / "裁决单.json"
    page.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    text = tmp_path / "贴回来的.txt"
    text.write_text("【背包与装备栏】\nE1 装备栏要不要单独做：A（做两格装备栏（第 1 轮的乙））\n"
                    "E2 坏了的工具（多人时）：B（空着，玩家手动换）\n"
                    "【战斗】\nF1 倒地后能不能被队友拉起：（未选）\n", encoding="utf-8")
    assert rr.main([str(page), "--text", str(text)]) == 0
    out = capsys.readouterr().out
    assert "| E1 | 装备栏要不要单独做 | A 做两格装备栏（第 1 轮的乙） | 是 |" in out
    assert "| E2 |" in out and "B 空着，玩家手动换" in out
    assert "未选：F2, F1" in out


def test_pasted_text_unreadable_choice_line_stops(tmp_path, capsys):
    """以题号开头、却认不出选项的行不能悄悄当成没选。"""
    page = _page(tmp_path)
    text = tmp_path / "贴回来的.txt"
    text.write_text("这是我的选择：\nE1 装备栏要不要单独做：A（做两格装备栏\n", encoding="utf-8")
    assert rr.main([str(page), "--text", str(text)]) == 1
    err = capsys.readouterr().err
    assert "E1" in err and "认不出" in err and "这是我的选择" not in err


def test_confirmation_is_not_counted_as_non_recommended(tmp_path, capsys):
    """确认题没有倾向：倾向列写「不适用」，不进「非倾向项」，单独提醒它不入账。"""
    page = _page(tmp_path)
    res = _result(tmp_path, {"E1": "A", "E2": "A", "F1": "A", "F2": "A"})
    assert rr.main([str(page), str(res)]) == 0
    out = capsys.readouterr().out
    assert "| F2 |" in out and "| 不适用 |" in out
    assert "非倾向项" not in out
    assert "确认题：F2" in out


def test_required_note_missing_is_pending(tmp_path, capsys):
    page = _page(tmp_path)
    res = _result(tmp_path, {"E1": "A", "E2": "A", "F1": "A", "F2": "B"})
    assert rr.main([str(page), str(res)]) == 0
    out = capsys.readouterr().out
    assert "待补充：F2" in out
    res = _result(tmp_path, {"E1": "A", "E2": "A", "F1": "A", "F2": "B"}, {"F2": "任务系统"})
    assert rr.main([str(page), str(res)]) == 0
    assert "待补充" not in capsys.readouterr().out


def test_confirmation_only_sheet_does_not_claim_rulings(tmp_path, capsys):
    """单上只有确认题时，不能总结成「裁决题全部选了倾向」。"""
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    combat = next(g for g in data["groups"] if g["id"] == "combat")
    data["groups"] = [{"id": "combat", "title": "战斗", "items": combat["items"][:1]}]
    page = tmp_path / "裁决单.json"
    page.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    res = _result(tmp_path, {"F2": "A"})
    assert rr.main([str(page), str(res)]) == 0
    out = capsys.readouterr().out
    assert "确认题：F2" in out and "裁决题全部选了倾向" not in out


# ---- 盲选：结果里多了 first（点「定了」时选的那项）和 blind（哪几题是盲选） ----

def _blind_result(tmp_path, choices, first, blind=("E1", "E2", "F1"), notes=None, **more):
    body = {"date": "2026-09-22", "choices": choices, "notes": notes or {}, "first": first, "done": True}
    if blind is not None:
        body["blind"] = list(blind) if isinstance(blind, tuple) else blind
    body.update(more)
    p = tmp_path / "裁决结果.json"
    p.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    return p


def test_blind_first_pick_is_shown_next_to_the_final_choice(tmp_path, capsys):
    """三种情况都要认得出：先选就是倾向；先选不是、看过倾向改成倾向；先选不是、看过也没改。
    每一格都把先选的和最后选的写出来，不用「它」指代。"""
    page = _page(tmp_path)
    res = _blind_result(tmp_path, {"E1": "A", "E2": "A", "F1": "B", "F2": "A"}, {"E1": "A", "E2": "B", "F1": "B"})
    assert rr.main([str(page), str(res)]) == 0
    out = capsys.readouterr().out
    row = {line.split("|")[1].strip(): line for line in out.splitlines() if line.startswith("| ")}
    assert "是（盲选，先选 A，没改）" in row["E1"]
    assert "是（盲选，先选 B，看过倾向后改成 A）" in row["E2"]
    assert "否（盲选，先选 B，没改）" in row["F1"]
    assert "盲选" not in row["F2"]
    assert ("盲选题：E1, E2, F1 —— 先选就是倾向 1 道，其中看过倾向后改掉 0 道；"
            "先选不是倾向 2 道，其中看过倾向后改成倾向 1 道") in out
    assert "非倾向项：F1" in out


def test_blind_choice_never_confirmed_is_not_a_ruling_yet(tmp_path, capsys):
    """选了却没点「定了」：倾向用户还没看到，不能当成拍完；也不能由 agent 在聊天里把倾向说出来，
    那样这题就不是盲选了。让用户回页面点。"""
    page = _page(tmp_path)
    res = _blind_result(tmp_path, {"E1": "A", "E2": "A", "F1": "A", "F2": "A"}, {"E1": "A", "E2": "A"})
    assert rr.main([str(page), str(res)]) == 0
    out = capsys.readouterr().out
    line = next(l for l in out.splitlines() if l.startswith("盲选没点「定了」"))
    assert "F1" in line and "回页面" in line and "别在聊天里" in line
    assert "这不是跳过复述的理由" not in out


def test_blind_record_that_does_not_match_the_sheet_means_wrong_file(tmp_path, capsys):
    page = _page(tmp_path)
    res = _blind_result(tmp_path, {"E1": "A"}, {"E1": "Q"})
    assert rr.main([str(page), str(res)]) == 1
    assert "E1" in capsys.readouterr().err
    res = _blind_result(tmp_path, {"E1": "A"}, {"E1": "A"}, blind=("E1", "Z9"))
    assert rr.main([str(page), str(res)]) == 1
    assert "Z9" in capsys.readouterr().err


def test_first_pick_outside_the_recorded_blind_set_is_not_a_blind_pick(tmp_path, capsys):
    """盲选过的单后来关掉盲选重建，浏览器里还留着旧的 first：结果里 blind 是空的，这些 first 不算数。"""
    page = _page(tmp_path)
    res = _blind_result(tmp_path, {"E1": "A", "E2": "A", "F1": "A", "F2": "A"}, {"E1": "B"}, blind=())
    assert rr.main([str(page), str(res)]) == 0
    out = capsys.readouterr().out
    assert "盲选" not in out


def test_result_without_a_blind_list_falls_back_to_first(tmp_path, capsys):
    page = _page(tmp_path)
    res = _blind_result(tmp_path, {"E1": "A"}, {"E1": "B"}, blind=None)
    assert rr.main([str(page), str(res)]) == 0
    assert "是（盲选，先选 B，看过倾向后改成 A）" in capsys.readouterr().out


def test_result_fields_of_the_wrong_shape_are_reported_not_crashed(tmp_path, capsys):
    page = _page(tmp_path)
    for name, kwargs in (("first", {"first": ["E1"]}), ("first", {"first": {"E1": 3}}),
                         ("blind", {"first": {}, "blind": "E1"}), ("blind", {"first": {}, "blind": [1]}),
                         ("choices", {"first": {}, "choices": ["E1"]}), ("notes", {"first": {}, "notes": "随便"})):
        choices = kwargs.pop("choices", {"E1": "A"})
        notes = kwargs.pop("notes", None)
        res = _blind_result(tmp_path, choices, kwargs.pop("first"), notes=notes, **kwargs)
        if notes is not None:   # _blind_result 把假值换成 {}，这里要原样写进去
            body = json.loads(res.read_text(encoding="utf-8"))
            body["notes"] = notes
            res.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        assert rr.main([str(page), str(res)]) == 1, kwargs
        assert name in capsys.readouterr().err


def test_pasted_text_carries_the_blind_lines(tmp_path, capsys):
    """页面「复制结果文字」里盲选题多一行；没点「定了」的那题文字里写成未选（选项字母会透出倾向），
    但它和真没选的要分开报：一个让用户回页面点「定了」，一个问是不是漏了。"""
    page = _page(tmp_path)
    text = tmp_path / "贴回来的.txt"
    text.write_text("【背包与装备栏】\nE1 装备栏要不要单独做：A（做两格装备栏）\n    盲选：先选 B\n    备注：先这样\n"
                    "E2 坏了的工具：（未选）\n    盲选：选了，还没点「定了」\n"
                    "【战斗】\nF2 请确认：A（没有）\nF1 倒地后能不能被队友拉起：（未选）\n    盲选：还没选\n", encoding="utf-8")
    assert rr.main([str(page), "--text", str(text)]) == 0
    out = capsys.readouterr().out
    assert "是（盲选，先选 B，看过倾向后改成 A）" in out and "先这样" in out
    assert "未选：F1" in out
    assert "盲选没点「定了」：E2" in out
    assert "盲选题：E1 —— 先选就是倾向 0 道，其中看过倾向后改掉 0 道；先选不是倾向 1 道，其中看过倾向后改成倾向 1 道" in out


def test_pasted_text_with_a_blind_line_it_cannot_read_stops(tmp_path, capsys):
    """盲选那一行认不出、或一题有两行：贴回来的文字被改过或贴坏了，不猜。"""
    page = _page(tmp_path)
    head = "【背包与装备栏】\nE1 装备栏要不要单独做：A（做两格装备栏）\n"
    for tail in ("    盲选：先选了 B 吧\n", "    盲选：先选 B\n    盲选：还没选\n", "    盲选：\n"):
        text = tmp_path / "贴回来的.txt"
        text.write_text(head + tail, encoding="utf-8")
        assert rr.main([str(page), "--text", str(text)]) == 1, tail
        err = capsys.readouterr().err
        assert "E1" in err and "盲选" in err


# ---- 第二轮复核后补的：复述表不能透出没确认的盲选、结果文件里不该有的东西要报 ----

def test_json_result_keeps_an_unconfirmed_blind_pick_out_of_the_table(tmp_path, capsys):
    """结果文件里盲选题选了却没点「定了」：那一行不写他选了哪项、是不是倾向。
    二选一时「B，否」就等于说了倾向是 A，而复述表是原样给用户看的。和贴回文字的那一路写成一样。"""
    page = _page(tmp_path)
    res = _blind_result(tmp_path, {"E1": "A", "E2": "A", "F1": "B", "F2": "A"}, {"E1": "A", "E2": "A"},
                        notes={"F1": "再想想"})
    assert rr.main([str(page), str(res)]) == 0
    out = capsys.readouterr().out
    title = rr.index_page(json.loads(EXAMPLE.read_text(encoding="utf-8")))["F1"]["title"]
    row = next(line for line in out.splitlines() if line.startswith("| F1 |"))
    assert row == "| F1 | %s | （盲选，选了没点「定了」） | | 再想想 | |" % title
    assert "非倾向项" not in out and "盲选没点「定了」：F1" in out


def test_pasted_text_blind_line_is_never_skipped(tmp_path, capsys):
    """半角冒号照认。跟在题目行后面、以「盲选」开头却读不出的行要停下来：
    悄悄跳过的话，这题会被当成没盲选的题算进去。"""
    page = _page(tmp_path)
    head = "【背包与装备栏】\nE1 装备栏要不要单独做：A（做两格装备栏）\n"
    text = tmp_path / "贴回来的.txt"
    text.write_text(head + "    盲选:先选 B\n", encoding="utf-8")
    assert rr.main([str(page), "--text", str(text)]) == 0
    assert "是（盲选，先选 B，看过倾向后改成 A）" in capsys.readouterr().out
    for tail in ("    盲选 先选 B\n", "盲选先选B\n"):
        text.write_text(head + tail, encoding="utf-8")
        assert rr.main([str(page), "--text", str(text)]) == 1, tail
        err = capsys.readouterr().err
        assert "E1" in err and "盲选" in err


def test_done_that_is_not_a_boolean_is_rejected(tmp_path, capsys):
    """"done": "false" 按真假值算会变成已交。页面只写 true 或 false。"""
    page = _page(tmp_path)
    res = _result(tmp_path, {"E1": "A"}, done="false")
    assert rr.main([str(page), str(res)]) == 1
    assert "done" in capsys.readouterr().err


def test_note_under_a_key_not_on_the_sheet_is_mentioned_not_rejected(tmp_path, capsys):
    """备注的键不在单上不算拿错文件（有人事后把聊天里补定的事用自拟的键记在这里），
    但表里列不出它，要提一句，免得删掉的题留下的备注悄悄丢了。"""
    page = _page(tmp_path)
    res = _result(tmp_path, {"E1": "A"}, {"会后补记": "补充意见", "Q98": "  "})
    assert rr.main([str(page), str(res)]) == 0
    line = next(l for l in capsys.readouterr().out.splitlines() if l.startswith("备注里有单上没有的题号"))
    assert "会后补记" in line and "Q98" not in line


def test_result_file_carrying_the_text_parsers_own_fields_is_read_normally(tmp_path, capsys):
    """pending、unread、blind_unread 是读贴回文字时才加的；结果文件里带着这几项不认，也不能因此崩。"""
    page = _page(tmp_path)
    res = _blind_result(tmp_path, {"E1": "A"}, {"E1": "A"}, blind=("E1",),
                        pending=["E1"], unread=[{}], blind_unread=[1])
    assert rr.main([str(page), str(res)]) == 0
    assert "是（盲选，先选 A，没改）" in capsys.readouterr().out
