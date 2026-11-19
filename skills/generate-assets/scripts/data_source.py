"""数据源加载 + filter（json_dict / json_list / inline / csv / command）。

每个 loader 返回 list[dict]，每个 dict 至少含 "id"（json_dict 和 inline 用 key 当 id）。
filter 用 hardcoded operator dict（toppings_len / 字段值相等）。
"""
from __future__ import annotations

import csv
import json
import locale
import os
import shlex
import subprocess
from pathlib import Path
from typing import Any


# -------------------- 数据源加载 --------------------

def load_data_source(spec: dict, project_root: Path) -> list[dict]:
    """根据 spec.type 分派到 loader。

    spec 字段：
      - type: "json_dict" / "json_list" / "inline" / "csv" / "command"
      - path: (json_* / csv) 相对 project_root 的文件路径
      - items: (inline) yaml 内嵌 dict
      - command: (command) 参数数组，不经 shell，在 project_root 下运行；
        标准输出是 JSON 数组，每项一个行对象（列名 → 字符串值）
      - id_column: (csv / command) 哪一列当 id，按精确/唯一前缀匹配列名
      - columns: (csv / command, 可选) {表里的列名: item 里的字段名}
      - encoding: (csv / command, 可选) 文件或标准输出的编码，缺省 utf-8-sig
      - filter: (可选) 简单 dict，过滤条件（见 _apply_filter）

    返回：list[dict]，每个 dict 必含 "id" 字段。
    """
    if not isinstance(spec, dict):
        raise ValueError(f"data_source 必须是 dict，得到 {type(spec).__name__}")

    src_type = spec.get("type")
    if src_type is None:
        raise ValueError("data_source 缺少 'type' 字段")

    if src_type == "json_dict":
        items = _load_json_dict(spec, project_root)
    elif src_type == "json_list":
        items = _load_json_list(spec, project_root)
    elif src_type == "inline":
        items = _load_inline(spec)
    elif src_type == "csv":
        items = _load_csv(spec, project_root)
    elif src_type == "command":
        items = _load_command(spec, project_root)
    else:
        raise ValueError(
            f"未知 data_source type: {src_type!r}"
            "（支持：json_dict / json_list / inline / csv / command）"
        )

    flt = spec.get("filter")
    if flt:
        items = _apply_filter(items, flt)

    return items


def _resolve_path(rel: str, project_root: Path) -> Path:
    """解析相对路径（接受 res:// 前缀）。"""
    if rel.startswith("res://"):
        rel = rel[len("res://"):]
    p = Path(rel)
    if p.is_absolute():
        return p
    return project_root / p


def _match_column(name: str, header: list[str], *, where: str) -> str:
    """把配置里写的列名匹配到表头里的实际列名。

    精确优先，其次唯一前缀 —— 策划表的表头常带括注
    （「攻击系数K（等级*K=攻击力）」），配置里只写短名。

    与使用方项目里核对数据表的脚本用同一套列名匹配策略：
    同一份 CSV 在两个工具里对不上列，是那个项目明令禁止的双口径。
    差别只在匹配失败时本函数抛错而不是返回 None —— 配置错误该在开跑前报，
    不该拖到渲染阶段变成一个看不懂的 KeyError。

    「精确优先」不是多余的：表里同时有「名字」和「名字（旧）」时，
    找「名字」必须命中前者，而不是报前缀歧义。
    """
    exact = [h for h in header if h == name]
    if exact:
        return exact[0]

    prefixed = [h for h in header if h.startswith(name)]
    if len(prefixed) == 1:
        return prefixed[0]
    if len(prefixed) > 1:
        raise ValueError(
            "{} 里的列名 {!r} 匹配到多列，无法判断用哪个：{}。"
            "把它写得更长一些以区分。".format(where, name, prefixed)
        )
    raise ValueError(
        "{} 里的列名 {!r} 在表头里找不到。可用列名：{}".format(where, name, header)
    )


def _load_json_dict(spec: dict, project_root: Path) -> list[dict]:
    path = spec.get("path")
    if not path:
        raise ValueError("data_source.type=json_dict 必须设 'path'")
    full = _resolve_path(path, project_root)
    if not full.exists():
        raise FileNotFoundError(f"data_source 路径不存在: {full}")
    with full.open(encoding="utf-8") as f:
        raw = json.load(f)
    if not isinstance(raw, dict):
        raise ValueError(
            f"data_source.type=json_dict 期望 JSON 顶层为 dict，{full} 实际为 {type(raw).__name__}"
        )
    items: list[dict] = []
    for key, value in raw.items():
        if not isinstance(value, dict):
            raise ValueError(
                f"json_dict 的 value 必须是 dict（key={key!r}），实际 {type(value).__name__}"
            )
        item = dict(value)
        # key 当 id；如果 value 已含 id 且不一致，尊重 value.id 但仍以 key 为 dict-key
        item.setdefault("id", key)
        items.append(item)
    return items


def _load_json_list(spec: dict, project_root: Path) -> list[dict]:
    path = spec.get("path")
    if not path:
        raise ValueError("data_source.type=json_list 必须设 'path'")
    full = _resolve_path(path, project_root)
    if not full.exists():
        raise FileNotFoundError(f"data_source 路径不存在: {full}")
    with full.open(encoding="utf-8") as f:
        raw = json.load(f)
    if not isinstance(raw, list):
        raise ValueError(
            f"data_source.type=json_list 期望 JSON 顶层为 list，{full} 实际为 {type(raw).__name__}"
        )
    items: list[dict] = []
    for i, value in enumerate(raw):
        if not isinstance(value, dict):
            raise ValueError(
                f"json_list 第 {i} 个元素必须是 dict，实际 {type(value).__name__}"
            )
        if "id" not in value:
            raise ValueError(f"json_list 第 {i} 个元素缺少 'id' 字段: {value!r}")
        items.append(dict(value))
    return items


def _load_inline(spec: dict) -> list[dict]:
    items_raw = spec.get("items")
    if items_raw is None:
        raise ValueError("data_source.type=inline 必须设 'items'")
    if not isinstance(items_raw, dict):
        raise ValueError(
            f"data_source.type=inline 的 items 必须是 dict，实际 {type(items_raw).__name__}"
        )
    items: list[dict] = []
    for key, value in items_raw.items():
        if not isinstance(value, dict):
            raise ValueError(
                f"inline 的 value 必须是 dict（key={key!r}），实际 {type(value).__name__}"
            )
        item = dict(value)
        item.setdefault("id", key)
        items.append(item)
    return items


def _load_csv(spec: dict, project_root: Path) -> list[dict]:
    """读策划表。

    列名按 _match_column 的规则匹配（精确优先、其次唯一前缀），所以配置里
    写短名即可，不必抄表头里那一长串括注。

    单元格值一律保持字符串：CSV 没有类型信息，一旦转换就丢了原始表示
    （"001" 的前导零、"0.4~3" 这种范围写法），而且同一列的取值类型会变得
    不稳定。注意现有 derived_fields 的 DSL 只有 join/upper/lower/title，
    没有数值转换，字段参数也只认 ASCII 标识符。

    宁可报错不要静默丢数据：重复列名、超宽行、别名撞车都直接抛，
    因为它们会让 prompt 里的 {字段} 和输出文件名对不上，那种 bug 极难查。
    """
    path = spec.get("path")
    if not path:
        raise ValueError("data_source.type=csv 必须设 'path'")
    id_column = _require_id_column(spec, "csv")

    full = _resolve_path(path, project_root)
    if not full.exists():
        raise FileNotFoundError(f"data_source 路径不存在: {full}")

    # utf-8-sig：在线表格导出的 CSV 常带 BOM，用 utf-8 读会让第一个列名
    # 多出 ﻿，前缀匹配随之失效且报错完全看不出原因。
    # 它也能正确读不带 BOM 的文件。
    encoding = spec.get("encoding") or "utf-8-sig"
    with full.open(encoding=encoding, newline="") as f:
        reader = csv.reader(f)
        # 记录每条记录的**起始物理行**：单元格里可以有换行，
        # 「第几条记录」和「第几行」会错开，报错要按人看得到的行号说。
        records: list[tuple[int, list[str]]] = []
        prev_end = 0
        for row in reader:
            records.append((prev_end + 1, row))
            prev_end = reader.line_num

    if not records:
        raise ValueError(f"CSV 是空的，读不到表头: {full}")

    header = [h.strip() for h in records[0][1]]
    if not any(header):
        raise ValueError(
            f"{full} 的表头是空的（第 1 行没有任何列名）。"
            "开头如果有空行，删掉它 —— 表头必须是第一行。"
        )

    seen_cols: dict[str, int] = {}
    for idx, col in enumerate(header):
        if not col:
            continue
        if col in seen_cols:
            raise ValueError(
                "{} 的表头有重复列名 {!r}（第 {} 列和第 {} 列）。"
                "重复列会让 id 取自前一列、字段值取自后一列，"
                "prompt 里的占位符和输出文件名就对不上了。".format(
                    full, col, seen_cols[col] + 1, idx + 1
                )
            )
        seen_cols[col] = idx

    data_rows = [(f"第 {line_no} 行", row) for line_no, row in records[1:]]
    return _rows_to_items(header, data_rows, spec, id_column=id_column, source=str(full))


def _require_id_column(spec: dict, src_type: str) -> str:
    id_column = spec.get("id_column")
    if not id_column:
        raise ValueError(
            f"data_source.type={src_type} 必须设 'id_column' —— id 决定输出文件名，"
            "没法从表里猜"
        )
    return id_column


def _rows_to_items(header: list, records: list, spec: dict, *,
                   id_column: str, source: str) -> list[dict]:
    """表头 + 各行 → 条目。csv 与 command 共用这一份：列名匹配、columns 别名、
    空行、空 id 的口径只有一处，两种数据源不会各说各的。

    header：去过首尾空白的列名，空名的列跳过；非空列名由调用方保证不重复。
    records：[(位置, 单元格列表)]。位置是报错里给人看的那段（「第 3 行」「第 3 条」），
    `source` 是报错开头的出处（文件路径、命令）。
    """
    id_col = _match_column(id_column, header, where="id_column")
    id_idx = header.index(id_col)
    named = {col for col in header if col}

    # columns: {表里的列名(短名): item 里的字段名}
    mapping_raw = spec.get("columns")
    if mapping_raw is None:
        mapping_raw = {}
    if not isinstance(mapping_raw, dict):
        raise ValueError(
            f"data_source.columns 必须是映射（列名 → 字段名），"
            f"实际是 {type(mapping_raw).__name__}"
        )

    renames: dict[str, str] = {}
    alias_from: dict[str, str] = {}
    for src_name, dst_name in mapping_raw.items():
        actual = _match_column(str(src_name), header, where="columns 的键")
        dst = str(dst_name)
        if dst == "id":
            raise ValueError(
                "columns 不能把 {!r} 映射成 'id' —— id 是保留字段，"
                "由 id_column 决定。".format(actual)
            )
        if dst in named:
            raise ValueError(
                "columns 把 {!r} 映射成 {!r}，但表里已经有一列叫 {!r}。"
                "谁覆盖谁取决于列顺序，所以这里直接拒绝：换个别名。".format(
                    actual, dst, dst
                )
            )
        if dst in alias_from:
            raise ValueError(
                "columns 把 {!r} 和 {!r} 都映射成了 {!r}，只能留一个。".format(
                    alias_from[dst], actual, dst
                )
            )
        if actual in renames:
            # 两个键前缀匹配到同一列（如「名字」和「名」都命中「名字」），
            # 不拦的话后写的别名会静默覆盖前一个
            raise ValueError(
                "columns 里有两个键都匹配到列 {!r}（别名 {!r} 和 {!r}），"
                "把键写得更长一些以区分。".format(actual, renames[actual], dst)
            )
        alias_from[dst] = actual
        renames[actual] = dst

    items: list[dict] = []
    for where, row in records:
        if not any((cell or "").strip() for cell in row):
            continue        # 整行空：导出的 CSV 常带尾部空行

        if len(row) > len(header):
            # 只有 csv 走得到：command 的单元格是按列名对齐出来的
            raise ValueError(
                "{} {}有 {} 个单元格，表头只有 {} 列。"
                "多出来的会被丢掉，所以这里直接报错 —— 检查这行是不是多了逗号。"
                .format(source, where, len(row), len(header))
            )

        item: dict[str, Any] = {}
        for i, col in enumerate(header):
            if not col:
                continue
            value = row[i] if i < len(row) else ""
            item[col] = value
            if col in renames:
                item[renames[col]] = value

        raw_id = (row[id_idx] if id_idx < len(row) else "").strip()
        if not raw_id:
            raise ValueError(
                "{} {}的 {!r} 是空的。id 决定输出文件名，不能为空 —— "
                "删掉这行或补上 id。".format(source, where, id_col)
            )
        item["id"] = raw_id
        items.append(item)

    return items


# -------------------- command：项目自己的命令给出行 --------------------

class _JsonObject(list):
    """`object_pairs_hook` 的产物：键值对原样留着（重复键也在），逐行查的时候才能说出是第几条。"""


def _json_kind(value) -> str:
    if isinstance(value, _JsonObject):
        return "对象"
    if isinstance(value, list):
        return "数组"
    if isinstance(value, str):
        return "字符串"
    if isinstance(value, bool):
        return "布尔值"
    if value is None:
        return "null"
    return "数字"


def _format_argv(argv: list) -> str:
    """能直接粘进终端重跑的写法 —— 报错时人要能自己跑一遍看输出。"""
    return subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)


def _decode_stderr(raw: bytes, *, max_lines: int = 12, max_chars: int = 1500) -> str:
    """stderr 的末尾几行。编码不由我们定：先按 UTF-8，不行就按系统代码页、坏字节替换。"""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode(locale.getpreferredencoding(False) or "utf-8", errors="replace")
    lines = text.strip().splitlines()
    return "\n".join(lines[-max_lines:])[-max_chars:]


def _command_argv(spec: dict) -> list:
    argv = spec.get("command")
    if argv is None:
        raise ValueError(
            "data_source.type=command 必须设 'command' —— 参数数组，"
            "例如 [python, tools/print_rows.py, docs/table.html]"
        )
    if isinstance(argv, str):
        # 字符串怎么拆成参数，Windows 和别的系统规则不一样；交给 shell 又会引入
        # 引号、通配符、注入这一整套问题。所以只收数组。
        raise ValueError(
            f"data_source.command 要写成参数数组，不经 shell：{argv!r} 拆成 "
            "[程序, 参数1, 参数2, …] 的形式。要管道、重定向这类 shell 功能的话，"
            "写进项目自己的脚本里"
        )
    if not isinstance(argv, list) or not argv:
        raise ValueError(
            f"data_source.command 应为非空的参数数组，实际是 {type(argv).__name__}（{argv!r}）"
        )
    for i, arg in enumerate(argv, 1):
        if not isinstance(arg, str) or not arg:
            raise ValueError(
                f"data_source.command 的第 {i} 个参数应为非空字符串，实际是 "
                f"{type(arg).__name__}（{arg!r}）。数字、true/false 这类值加引号"
            )
    return list(argv)


def _load_command(spec: dict, project_root: Path) -> list[dict]:
    """运行项目自己的命令，读它打印的行。

    表的格式五花八门（嵌在 HTML 里的数据块、数据库、别的工具的导出），在这里
    挨个加解析器，插件就和某个项目的格式绑死了。读表的那段逻辑项目自己已经有，
    让它把行打印出来，这边只管「行之后」的事 —— 那部分和 csv 是同一份
    （_rows_to_items），列名匹配、别名、空 id 的口径不会分家。

    约定：
      - 参数数组，不经 shell；工作目录是 project_root，参数里的相对路径相对工程根
      - 标准输入是空的（命令不能等人输入，否则校验会卡住）
      - 标准输出是一个 JSON 数组，每项一个对象，键是列名，值是字符串
      - 退出码非 0 算失败，stderr 末尾几行进报错
    """
    argv = _command_argv(spec)
    id_column = _require_id_column(spec, "command")
    shown = _format_argv(argv)
    source = f"data_source.command（{shown}）的输出"

    root = Path(project_root)
    if not root.is_dir():
        raise ValueError(f"data_source.command 要在工程根下运行，但工程根不是目录：{root}")
    try:
        proc = subprocess.run(
            argv, cwd=str(root), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
        )
    except FileNotFoundError:
        raise ValueError(
            f"data_source.command 跑不起来：找不到程序 {argv[0]!r}（工作目录 {root}）。"
            "第一个参数写 PATH 里有的程序名（如 python、node）或它的完整路径，"
            "脚本路径放在后面当参数"
        ) from None
    except OSError as e:
        raise ValueError(f"data_source.command 跑不起来（{shown}）：{e}") from None

    if proc.returncode != 0:
        tail = _decode_stderr(proc.stderr)
        raise ValueError(
            f"data_source.command 失败，退出码 {proc.returncode}（{shown}，工作目录 {root}）"
            + (f"。stderr 末尾：\n{tail}" if tail else "，stderr 是空的")
        )

    encoding = spec.get("encoding") or "utf-8-sig"
    try:
        text = proc.stdout.decode(encoding)
    except LookupError:
        raise ValueError(f"data_source.encoding={encoding!r} 不是认得的编码名") from None
    except UnicodeDecodeError as e:
        raise ValueError(
            f"{source}不是 {encoding} 编码（第 {e.start} 个字节起）。Windows 上 Python 往管道里 "
            "print 默认用系统代码页而不是 UTF-8：让命令输出纯 ASCII 的 JSON"
            "（json.dumps 缺省的 ensure_ascii=True），或写 "
            "sys.stdout.buffer.write(text.encode('utf-8'))；输出确实是别的编码就用 "
            "data_source.encoding 指明"
        ) from None

    if not text.strip():
        raise ValueError(f"{source}是空的 —— 期望一个 JSON 数组，每项一个行对象")
    try:
        raw = json.loads(text, object_pairs_hook=_JsonObject)
    except json.JSONDecodeError as e:
        head = text.strip()[:120]
        raise ValueError(
            f"{source}不是合法的 JSON（第 {e.lineno} 行第 {e.colno} 列：{e.msg}）。"
            f"输出开头：{head!r}。标准输出只能放那个 JSON 数组，日志和提示写到 stderr"
        ) from None
    if isinstance(raw, _JsonObject) or not isinstance(raw, list):
        raise ValueError(
            f"{source}应是 JSON 数组（每项一个行对象），实际顶层是{_json_kind(raw)}"
        )

    header: list[str] = []
    in_header: set = set()
    rows: list[tuple[str, dict]] = []
    for number, obj in enumerate(raw, 1):
        where = f"第 {number} 条"
        if not isinstance(obj, _JsonObject):
            raise ValueError(
                f"{source} {where}应是对象（列名 → 值），实际是{_json_kind(obj)}"
            )
        cells: dict[str, str] = {}
        raw_keys: dict[str, str] = {}
        for key, value in obj:
            if not isinstance(value, str):
                shown_value = json.dumps(value, ensure_ascii=False)[:60] \
                    if not isinstance(value, _JsonObject) else "{…}"
                raise ValueError(
                    f"{source} {where}的 {key!r} 应是字符串，实际是{_json_kind(value)}"
                    f"（{shown_value}）。值一律按字符串处理（和 csv 一样，转了类型就丢原始写法），"
                    "数字也输出成字符串"
                )
            name = key.strip()
            if not name:
                continue    # 空列名跳过，和 csv 的空表头列一样
            if name in cells:
                same = ("出现了两次" if raw_keys[name] == key
                        else f"和 {raw_keys[name]!r} 去掉首尾空白后相同")
                raise ValueError(
                    f"{source} {where}的列名 {key!r} {same}。重复列只会留下一个值，"
                    "和 csv 的重复表头一样直接拒绝"
                )
            cells[name] = value
            raw_keys[name] = key
            if name not in in_header:
                in_header.add(name)
                header.append(name)
        rows.append((where, cells))

    if not header:
        return []           # 没有行（或全是空对象）：没有列可查，计划层会提示「没有条目」

    # 列的集合是所有行里出现过的键；某行缺的键补空字符串，和 csv 的短行一样
    records = [(where, [cells.get(col, "") for col in header]) for where, cells in rows]
    return _rows_to_items(header, records, spec, id_column=id_column, source=source)


# -------------------- filter --------------------

# 已知的 *_len suffix operator
_LEN_SUFFIX = "_len"


def _apply_filter(items: list[dict], flt: dict) -> list[dict]:
    """简单条件过滤。每个 (key, expected) 必须满足。

    支持的 key 形式：
      - "field_len": int → len(item.get("field") or []) == int
      - "field": value → item.get("field") == value
    """
    if not isinstance(flt, dict):
        raise ValueError(f"filter 必须是 dict，得到 {type(flt).__name__}")

    out: list[dict] = []
    for item in items:
        if _matches_filter(item, flt):
            out.append(item)
    return out


def _matches_filter(item: dict, flt: dict) -> bool:
    for key, expected in flt.items():
        if not _matches_one(item, key, expected):
            return False
    return True


def _matches_one(item: dict, key: str, expected: Any) -> bool:
    # *_len → 长度比较
    if key.endswith(_LEN_SUFFIX):
        field = key[: -len(_LEN_SUFFIX)]
        seq = item.get(field)
        if seq is None:
            return False
        try:
            actual_len = len(seq)
        except TypeError:
            return False
        return actual_len == expected

    # 直接 equality
    return item.get(key) == expected
