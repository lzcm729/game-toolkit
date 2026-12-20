#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 裁决单.json 和用户的选择按 id 对上，打出复述表骨架。

    python read_rulings.py <裁决单.json> <裁决结果.json>
    python read_rulings.py <裁决单.json> --text <贴回来的结果文字.txt>   # 页面「复制结果文字」的兜底

「我打算怎么落」那一列留空给 agent 填；非倾向项和备注单独点名，提醒要复述。
结果文件的 id 或选项键对不上裁决单、date 对不上，都当成拿错了文件：退出码 1。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# 结果文字一行长这样：E1 装备栏要不要单独做：A（做两格装备栏）   或   …：（未选）
# 选项标签自己可能带全角括号（A（按实际感受到区别（第 1 轮的乙））），所以从行尾配对括号找键。
KEY_BEFORE = re.compile(r"：(?P<key>[A-Za-z0-9]*)$")
NOTE_LINE = re.compile(r"^\s*备注：(?P<note>.*)$")
# 盲选题在结果文字里多一行，页面只会写出三种：「盲选：先选 B」「盲选：选了，还没点「定了」」「盲选：还没选」。
# 跟在题目行后面、以「盲选」开头的都算这一行（冒号半角全角都认）；读不出就报，不猜也不跳过：
# 跳过了这题会被当成没盲选的题。
BLIND_LINE = re.compile(r"^\s*盲选(?P<rest>.*)$")
BLIND_REST = re.compile(r"^\s*[：:]\s*(?P<rest>.*)$")
BLIND_FIRST = re.compile(r"^先选\s*(?P<key>[A-Z][A-Z0-9]*)$")
BLIND_PENDING, BLIND_EMPTY = "选了，还没点「定了」", "还没选"
TEXT_ONLY = ("pending", "unread", "blind_unread")   # parse_text 自己加的三项，结果文件里不该有


def index_page(data: dict) -> dict:
    """id → {group, title, kind, need_note, opts: {key: (label, rec)}}"""
    out = {}
    for g in data.get("groups", []):
        for d in g.get("items", []):
            out[d["id"]] = {
                "group": g.get("title", ""),
                "title": d.get("title", ""),
                "kind": d.get("kind", "ruling"),
                "need_note": set(d.get("note_required", [])),
                "opts": {o[0]: (o[1], bool(len(o) > 3 and o[3])) for o in d.get("opts", [])},
            }
    return out


def parse_choice(line: str):
    """结果行 → (题号, 选项键；没选是 None)。认不出返回 None。"""
    s = line.rstrip()
    if not s.endswith("）"):
        return None
    depth = 0
    for i in range(len(s) - 1, -1, -1):
        if s[i] == "）":
            depth += 1
        elif s[i] == "（":
            depth -= 1
            if depth == 0:
                break
    else:
        return None
    m = KEY_BEFORE.search(s[:i])
    if not m or (not m.group("key") and s[i + 1:-1] != "未选"):
        return None
    did = s.strip().split(None, 1)[0].split("：", 1)[0]
    return did, m.group("key") or None


def parse_text(text: str) -> dict:
    """页面「复制结果文字」→ 和结果文件同形的 dict。多出三项：pending 是盲选题里选了却没点「定了」的
    （文字里它写成未选，选了哪项读不到）；unread、blind_unread 是认不出的行，交给 problems() 报。"""
    choices, notes, first, blind, pending, unread, blind_unread, last = {}, {}, {}, [], [], [], [], None
    for raw in text.splitlines():
        line = raw.rstrip()
        m = NOTE_LINE.match(line)
        if m and last:
            notes[last] = m.group("note").strip()
            continue
        m = BLIND_LINE.match(line)
        if m and last:
            rest = BLIND_REST.match(m.group("rest"))
            rest = rest.group("rest").strip() if rest else None
            got = BLIND_FIRST.match(rest or "")
            if last in blind or not (got or rest in (BLIND_PENDING, BLIND_EMPTY)):
                blind_unread.append((last, line.strip()))
                continue
            blind.append(last)
            if got:
                first[last] = got.group("key")
            elif rest == BLIND_PENDING:
                pending.append(last)
            continue
        got = parse_choice(line)
        if not got:
            if line.strip() and not line.strip().startswith("【"):
                unread.append(line.strip())
            continue
        last = got[0]
        if got[1]:
            choices[got[0]] = got[1]
    return {"choices": choices, "notes": notes, "first": first, "blind": blind, "pending": pending,
            "done": None, "date": None, "unread": unread, "blind_unread": blind_unread}


def from_file(result: dict) -> dict:
    """结果文件读出来的 dict：去掉只有 parse_text 才会加的三项。文件里带着这几项不认。"""
    return {k: v for k, v in result.items() if k not in TEXT_ONLY}


def blind_record(result: dict) -> "tuple[set, dict]":
    """结果 → (哪几题是盲选, {题号: 点「定了」时选的那项})。先过 problems() 再调。

    结果里记了 blind 就以它为准，first 里不在名单上的不算：盲选过的单后来关掉盲选重建，
    浏览器里还留着旧的 first。没记 blind 的才从 first 推。"""
    first = result.get("first") or {}
    if result.get("blind") is None:
        return set(first), dict(first)
    blind = set(result["blind"])
    return blind, {did: key for did, key in first.items() if did in blind}


def problems(items: dict, pdate, result: dict) -> list:
    """结果和裁决单对不上的地方：形状不对、日期不同、题号或选项键不在单上、认不出的行。
    空列表才能往下用。items 是 index_page() 的返回值。read_rulings 和 blind_stats 共用。"""
    errors = []
    for name, kind in (("choices", dict), ("notes", dict), ("first", dict), ("blind", list), ("pending", list)):
        value = result.get(name)
        if value is None:
            continue
        flat = (list(value) + list(value.values())) if isinstance(value, dict) else value
        if not isinstance(value, kind) or not all(isinstance(x, str) for x in flat):
            errors.append("结果里的 %s 不是页面写出来的样子（要是 %s）—— 拿错文件了，或文件被改过？"
                          % (name, "题号列表" if kind is list else "题号 → 文字"))
    if result.get("done") is not None and not isinstance(result["done"], bool):
        errors.append("结果里的 done 不是页面写出来的样子（要是 true 或 false）—— 拿错文件了，或文件被改过？")
    if errors:
        return errors
    if result.get("date") and pdate and result["date"] != pdate:
        errors.append("日期（date）对不上：裁决单是 %s，结果是 %s —— 拿错文件了？" % (pdate, result["date"]))
    for line in result.get("unread") or []:
        did = line.split(None, 1)[0].split("：", 1)[0]
        if did in items:
            errors.append("题 %s 那一行认不出选了哪项，核对贴回的原文：%s" % (did, line))
    for did, line in result.get("blind_unread") or []:
        errors.append("题 %s 的盲选那一行认不出，或者这题有两行盲选，核对贴回的原文：%s" % (did, line))
    for did, key in (result.get("choices") or {}).items():
        if did not in items:
            errors.append("结果里的题 %s 不在裁决单上 —— 拿错文件了？" % did)
        elif key not in items[did]["opts"]:
            errors.append("题 %s 选了不存在的选项 %r（有的是 %s）" % (did, key, "/".join(items[did]["opts"])))
    # 盲选：first 是用户点「定了」时选的那项（之后他还能改，改后的在 choices），blind 是这张单哪几题盲选
    blind, first = blind_record(result)
    for did in sorted(blind | set(result.get("pending") or [])):
        if did not in items:
            errors.append("盲选记录里的题 %s 不在裁决单上 —— 拿错文件了？" % did)
        elif did in first and first[did] not in items[did]["opts"]:
            errors.append("题 %s 的盲选记录里先选了不存在的选项 %r（有的是 %s）"
                          % (did, first[did], "/".join(items[did]["opts"])))
    return errors


def restate(page: dict, result: dict) -> "tuple[str, list]":
    """返回 (复述表文本, 错误列表)。"""
    items = index_page(page)
    pdate = page.get("page", {}).get("date")
    errors = problems(items, pdate, result)
    if errors:
        return "", errors
    choices = result.get("choices") or {}
    notes = result.get("notes") or {}
    blind, first = blind_record(result)
    held = set(result.get("pending") or [])   # 贴回的文字里：盲选题选了没点「定了」，选了哪项读不到

    if result.get("done") is None:
        done_text = "未知（贴回的文字）"
    elif result.get("done"):
        done_text = "已点「我选好了」"
    else:
        done_text = "没点「我选好了」"
    lines = ["# 复述表 · %s · %s" % (page["page"].get("title", ""), pdate or ""),
             "", "完成标记：%s" % done_text,
             "", "| 题号 | 题目 | 用户选的 | 倾向？ | 备注 | 我打算怎么落 |", "|---|---|---|---|---|---|"]
    unanswered, non_rec, noted, confirmed, pending = [], [], [], [], []
    blind_done, blind_open, blind_n = [], [], {"same": 0, "other": 0, "moved": 0, "left": 0}
    for did, meta in items.items():
        key = choices.get(did)
        note = (notes.get(did) or "").replace("\r", "")
        note_flat = " / ".join(s.strip() for s in note.split("\n") if s.strip())
        if did in held or (key and did in blind and did not in first):
            # 还不算拍了：倾向他没看过。这一行不写选了哪项、是不是倾向（二选一时「B，否」就等于说了倾向是 A），
            # 也不进「非倾向项」，等他回页面点了「定了」再说
            blind_open.append(did)
            lines.append("| %s | %s | （盲选，选了没点「定了」） | | %s | |" % (did, meta["title"], note_flat))
            continue
        if not key:
            unanswered.append(did)
            lines.append("| %s | %s | （未选） | | %s | |" % (did, meta["title"], note_flat))
            continue
        label, rec = meta["opts"][key]
        if meta["kind"] == "confirmation":
            confirmed.append(did)
            rec_text = "不适用"
        else:
            rec_text = "是" if rec else "否"
            if not rec:
                non_rec.append(did)
            if did in blind:
                blind_done.append(did)
                first_rec = meta["opts"][first[did]][1]
                blind_n["same" if first_rec else "other"] += 1
                blind_n["moved"] += int(not first_rec and rec)
                blind_n["left"] += int(first_rec and not rec)
                rec_text += ("（盲选，先选 %s，没改）" % key if first[did] == key
                             else "（盲选，先选 %s，看过倾向后改成 %s）" % (first[did], key))
        if key in meta["need_note"] and not note_flat:
            pending.append(did)
        if note_flat:
            noted.append(did)
        lines.append("| %s | %s | %s %s | %s | %s | |" % (did, meta["title"], key, label, rec_text, note_flat))
    lines.append("")
    if unanswered:
        lines.append("未选：%s —— 问用户是漏了还是有意跳过。" % ", ".join(unanswered))
    if pending:
        lines.append("待补充：%s —— 选的项要在备注里写清，备注是空的；问回去补上，不当成答完。" % ", ".join(pending))
    if non_rec:
        lines.append("非倾向项：%s —— 每条在表后写一句「我理解为……」。" % ", ".join(non_rec))
    if noted:
        lines.append("有备注：%s —— 每条在表后写一句「我读成……」；读不懂的写成问句，不猜。" % ", ".join(noted))
    if confirmed:
        lines.append("确认题：%s —— 答的是事实，回填事实和依据，不当成规则入账。" % ", ".join(confirmed))
    # 不当成拿错文件：事后把聊天里补定的事用自拟的键记进结果文件的备注，是有人在用的做法
    stray = [did for did, note in notes.items() if did not in items and note.strip()]
    if stray:
        lines.append("备注里有单上没有的题号：%s —— 表里没列。是删掉的题留下的，还是事后补记的，看一眼结果原文。" % ", ".join(stray))
    if blind_open:
        lines.append("盲选没点「定了」：%s —— 倾向用户还没看到，这几题不算拍完：请他回页面点「定了，看倾向」，看过再说选好了。"
                     "别在聊天里先把倾向告诉他，说了这题就不是盲选了。" % ", ".join(blind_open))
    if blind_done:
        lines.append("盲选题：%s —— 先选就是倾向 %d 道，其中看过倾向后改掉 %d 道；先选不是倾向 %d 道，其中看过倾向后改成倾向 %d 道。"
                     "只报数，不评价选得对不对。"
                     % (", ".join(blind_done), blind_n["same"], blind_n["left"], blind_n["other"], blind_n["moved"]))
    has_ruling = any(meta["kind"] == "ruling" for meta in items.values())
    if has_ruling and not (unanswered or pending or non_rec or noted or blind_open):
        lines.append("裁决题全部选了倾向、没有备注 —— 表照写，这不是跳过复述的理由。")
    return "\n".join(lines), []


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="裁决单 + 结果 → 复述表")
    ap.add_argument("page", help="裁决单.json")
    ap.add_argument("result", nargs="?", help="裁决结果.json")
    ap.add_argument("--text", help="贴回来的结果文字文件（- 读 stdin）")
    args = ap.parse_args(argv)
    if not args.result and not args.text:
        ap.error("要给 裁决结果.json，或 --text 结果文字")

    try:
        page = json.loads(Path(args.page).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print("读不了裁决单 %s：%s" % (args.page, exc), file=sys.stderr)
        return 1
    if args.text:
        text = sys.stdin.read() if args.text == "-" else Path(args.text).read_text(encoding="utf-8")
        result = parse_text(text)
    else:
        try:
            result = json.loads(Path(args.result).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print("读不了结果 %s：%s" % (args.result, exc), file=sys.stderr)
            return 1
        if not isinstance(result, dict):
            print("结果 %s 不是页面写出来的样子 —— 拿错文件了？" % args.result, file=sys.stderr)
            return 1
        result = from_file(result)
    table, errors = restate(page, result)
    if errors:
        print("对不上，先别复述：\n  - " + "\n  - ".join(errors), file=sys.stderr)
        return 1
    print(table)
    return 0


if __name__ == "__main__":
    sys.exit(main())
