#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把一个或几个目录下各张裁决单的盲选结果汇总成读数。只读，不改任何文件。

    python blind_stats.py <目录> [<目录> …]

找的是 裁决结果-<日期>.json，和用户把结果文字贴回来时存下的 裁决结果-<日期>.txt。每份结果和同目录的裁决单配对：
日期要一样（结果里没写日期的用文件名里的），题号和选项键都要在单上；配不上的不算，列在最后并写明原因。
同一张单（标题、日期、题号都一样）有多份结果（工作区副本、重新下载的）只算一份：点过「我选好了」的优先于没点的草稿，
再取 updatedAt 最新的。什么都没选的结果不算一份。带盲选题、还没点「我选好了」的草稿不算，另报有几张：
他可能刚点完「定了」、理由还没看完。以点开头的目录和 node_modules 不进去找。

读数分三块：
  盲选题      用户点「定了」时选的那项（先选）是不是倾向；看过倾向之后改没改。
  同批明示题  有盲选读数的那几张单里，没被抽中、倾向一直看得到的裁决题，选了倾向的占多少。
  没盲选的单  结果里没有盲选题的单（盲选功能之前的，或关掉了盲选的），选了倾向的占多少。
确认题没有倾向，都不算。只报数：先选和倾向不一样，不说明哪边对。
倾向按裁决单现在的标记算：单交回之后又改过倾向标记的，读数会跟着变，这种单别算进去。
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sys
from pathlib import Path

from read_rulings import blind_record, from_file, index_page, parse_text, problems

# 浏览器重复下载会在名字后面加「 (1)」，那不是日期的一部分
RESULT_NAME = re.compile(r"^裁决结果-(?P<date>.+?)(?: \(\d+\))?\.(?P<ext>json|txt)$")
DONE_RANK = {True: 2, None: 1, False: 0}   # 点过「我选好了」的 > 贴回的文字（不知道点没点）> 没点的草稿


def _load(path: Path) -> "dict | None":
    try:
        value = json.loads(path.read_bytes().decode("utf-8-sig"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def find_results(roots):
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d != "node_modules")
            for name in sorted(filenames):
                if RESULT_NAME.match(name):
                    yield Path(dirpath, name)


def load_result(path: Path) -> "dict | None":
    """读一份结果。贴回的文字没有日期，结果文件也可能没写：都用文件名里的。读不成返回 None。"""
    if path.suffix == ".json":
        result = _load(path)
        result = from_file(result) if result is not None else None
    else:
        try:
            result = parse_text(path.read_bytes().decode("utf-8-sig"))
        except (OSError, ValueError):
            return None
    if result is not None and not result.get("date"):
        result["date"] = RESULT_NAME.match(path.name).group("date")
    return result


def _sheets(folder: Path):
    for cand in sorted(folder.glob("*.json")):
        if cand.name.startswith("裁决结果"):
            continue
        data = _load(cand)
        if not data or not isinstance(data.get("page"), dict) or not isinstance(data.get("groups"), list):
            continue
        try:
            yield data, index_page(data)
        except (AttributeError, IndexError, KeyError, TypeError):
            continue


def find_sheet(res_path: Path, result: dict):
    """同目录里和这份结果对得上的裁决单 → (单, 题目索引, None)；没有就是 (None, None, 原因)。
    对得上 = problems() 一条都不报：日期一样，题号、选项键、盲选记录都在单上。"""
    why = "同目录里没有裁决单"
    for data, page in _sheets(res_path.parent):
        errors = problems(page, data["page"].get("date"), result)
        if not errors:
            return data, page, None
        why = errors[0]
    return None, None, why


def gather(roots) -> "tuple[list, list, int]":
    """返回 (每张单一份 (题目索引, 结果), 没算的 [(结果文件, 原因)], 没交的盲选草稿有几张)。"""
    best, orphans, drafts = {}, [], set()
    for res_path in find_results(roots):
        result = load_result(res_path)
        if result is None:
            orphans.append((res_path, "读不成结果"))
            continue
        data, page, why = find_sheet(res_path, result)
        if data is None:
            orphans.append((res_path, why))
            continue
        if not (result.get("choices") or result.get("pending")):
            continue   # 什么都没选：不是一份结果，也不能把同一张单有内容的那份挤掉
        key = (data["page"].get("title"), data["page"].get("date"), tuple(sorted(page)))
        done = result.get("done")
        if done is False and blind_record(result)[0]:
            drafts.add(key)
            continue
        rank = (DONE_RANK[done], str(result.get("updatedAt") or ""))
        if key not in best or rank >= best[key][0]:
            best[key] = (rank, page, result)
    return [(page, result) for _, page, result in best.values()], orphans, len(drafts - set(best))


def summarize(sheets) -> collections.Counter:
    n = collections.Counter()
    for page, result in sheets:
        choices = result.get("choices") or {}
        rulings = {did: meta for did, meta in page.items() if meta["kind"] == "ruling"}
        blind, first = blind_record(result)
        blind &= set(rulings)
        counted = [did for did in rulings if did in blind and did in first and did in choices]
        # 选了没点「定了」：结果文件里是有选择、没有 first；贴回的文字里是 pending
        n["open"] += len({did for did in blind if did in choices and did not in first}
                         | (set(result.get("pending") or []) & blind))
        for did in counted:
            opts = rulings[did]["opts"]
            first_rec, rec = opts[first[did]][1], opts[choices[did]][1]
            n["blind"] += 1
            n["same" if first_rec else "other"] += 1
            n["moved"] += int(not first_rec and rec)
            n["left"] += int(first_rec and not rec)
        n["blind_sheets"] += int(bool(counted))
        n["tried"] += int(bool(blind))   # 交回的、带盲选题的单：一道都没点「定了」的也算试过一张
        # 明示题只在两种单上算：有盲选读数的（同一批的对照），和压根没抽盲选题的（旧单基线）。
        # 抽了盲选题却一道都没点「定了」的单两边都不是。
        group = "shown" if counted else ("old" if not blind else None)
        shown = [did for did in rulings if did not in blind and did in choices]
        if group and shown:
            n[group] += len(shown)
            n[group + "_rec"] += sum(int(rulings[did]["opts"][choices[did]][1]) for did in shown)
            n["old_sheets"] += int(group == "old")
    return n


def _pct(part: int, whole: int) -> str:
    return "%.0f%%" % (100 * part / whole) if whole else "—"


def report(n: collections.Counter, orphans: list, drafts: int = 0) -> str:
    lines = []
    if n["blind"]:
        lines.append("盲选题 %d 道（%d 张单）" % (n["blind"], n["blind_sheets"]))
        lines.append("  先选就是倾向：%d 道（%s），其中看过倾向后改掉 %d 道"
                     % (n["same"], _pct(n["same"], n["blind"]), n["left"]))
        lines.append("  先选不是倾向：%d 道，看过倾向后改成倾向 %d 道、没改成倾向 %d 道"
                     % (n["other"], n["moved"], n["other"] - n["moved"]))
        lines.append("同一批单里没盲选的裁决题：%d 道%s" % (
            n["shown"], "，选了倾向 %d 道（%s）" % (n["shown_rec"], _pct(n["shown_rec"], n["shown"])) if n["shown"] else ""))
    else:
        lines.append("还没有盲选题的结果。")
    if n["tried"]:
        lines.append("交回的带盲选题的单：%d 张" % n["tried"])
    if n["open"]:
        lines.append("没点「定了」的盲选题 %d 道，不计入上面。" % n["open"])
    if drafts:
        lines.append("还没点「我选好了」的盲选草稿：%d 张，不计入上面。" % drafts)
    if n["old"]:
        lines.append("没盲选的单：%d 张，裁决题 %d 道，选了倾向 %d 道（%s）"
                     % (n["old_sheets"], n["old"], n["old_rec"], _pct(n["old_rec"], n["old"])))
    if orphans:
        lines.append("%d 份结果对不上，没算：" % len(orphans))
        lines.extend("  %s：%s" % (path, why) for path, why in orphans[:5])
        if len(orphans) > 5:
            lines.append("  …还有 %d 份" % (len(orphans) - 5))
    return "\n".join(lines)


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows 控制台默认 GBK
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="各张裁决单的盲选结果 → 汇总读数")
    ap.add_argument("roots", nargs="+", help="要找 裁决结果-*.json 的目录（项目根或评审目录）")
    args = ap.parse_args(argv)
    missing = [r for r in args.roots if not Path(r).is_dir()]
    if missing:
        print("不是目录：%s" % "、".join(missing), file=sys.stderr)
        return 1
    sheets, orphans, drafts = gather(args.roots)
    print(report(summarize(sheets), orphans, drafts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
