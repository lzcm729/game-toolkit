"""check_config — 配置校验。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import yaml

import check_config as cc
from check_config import check_config


def _write(tmp_path: Path, conf: dict, *, name: str = "asset-config.yaml") -> Path:
    """写配置。

    safe_dump 出来的 yaml 没有注释，而「必须询问」档的字段要求写来源注释。
    这里统一补上 —— 那条检查有自己的一组测试（用 _write_raw 直接写原文），
    别的测试不该被它干扰。
    """
    text = yaml.safe_dump(conf, sort_keys=False, allow_unicode=True)
    lines = []
    for line in text.splitlines():
        stripped = line.lstrip()
        name_part = stripped.split(":")[0] if ":" in stripped else ""
        # 名单从被测模块取，不硬编码 —— 两边分家的话，测试会静默失去覆盖。
        # 缩进限制同样要紧：以前给**任何**层级的同名键都塞来源注释，
        # 于是 item_overrides / columns 之下的误报被夹具结构性地遮住了。
        indent = line[: len(line) - len(stripped)]
        if name_part in cc._MUST_ASK_FIELDS and len(indent) <= 4:
            lines.append(f"{indent}# 来源：测试夹具")
        lines.append(line)
    p = tmp_path / name
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def _minimal(tmp_path: Path, **override) -> dict:
    (tmp_path / "items.json").write_text(
        json.dumps({"pearl": {"visual": "black pearls"}}), encoding="utf-8")
    conf = {
        "$schema_version": 1,
        "adapter": "filesystem",
        "output_root": "art",
        "categories": {
            "ingredients": {
                "data_source": {"type": "json_dict", "path": "items.json"},
                "prompt_template": "Icon of {visual}.",
            }
        },
    }
    conf.update(override)
    return conf


# 最小的「认得出的图」：只要文件头对。check 从 4.4.0 起会看文件头 ——
# 以前这里随手写的 b"png" / b"x" 占位字节，正是冷启动测试里 codex 指出
# 「存在性检查证明不了它是一张图」的那种假图。
_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8


def _messages(report) -> str:
    return chr(10).join(report.errors + report.governance + report.notes)


# -------------------- 通过的情况 --------------------

def test_valid_config_passes(tmp_path):
    cfg = _write(tmp_path, _minimal(tmp_path))
    report = check_config(cfg, tmp_path)
    assert report.errors == [], report.errors
    assert report.ok


def test_missing_output_dir_is_not_an_error(tmp_path):
    """输出目录还没建出来很正常 —— 生成时会自己 mkdir。"""
    conf = _minimal(tmp_path)
    conf["output_root"] = "art/not/created/yet"
    cfg = _write(tmp_path, conf)
    assert check_config(cfg, tmp_path).ok


# -------------------- 数据源 --------------------

def test_missing_data_source_file(tmp_path):
    conf = _minimal(tmp_path)
    conf["categories"]["ingredients"]["data_source"]["path"] = "nope.json"
    cfg = _write(tmp_path, conf)
    report = check_config(cfg, tmp_path)
    assert not report.ok
    msg = _messages(report)
    assert "ingredients" in msg and "nope.json" in msg


def test_duplicate_ids_reported(tmp_path):
    (tmp_path / "list.json").write_text(json.dumps([
        {"id": "dup", "visual": "a"}, {"id": "dup", "visual": "b"},
    ]), encoding="utf-8")
    conf = _minimal(tmp_path)
    conf["categories"]["ingredients"]["data_source"] = {
        "type": "json_list", "path": "list.json"}
    cfg = _write(tmp_path, conf)
    report = check_config(cfg, tmp_path)
    assert not report.ok
    assert "dup" in _messages(report)


def test_colliding_output_filenames_reported(tmp_path):
    """两个 item 产出同名文件，后写的覆盖先写的。"""
    (tmp_path / "list.json").write_text(json.dumps([
        {"id": "a", "visual": "x"}, {"id": "a", "visual": "y"},
    ]), encoding="utf-8")
    conf = _minimal(tmp_path)
    conf["categories"]["ingredients"]["data_source"] = {
        "type": "json_list", "path": "list.json"}
    cfg = _write(tmp_path, conf)
    assert not check_config(cfg, tmp_path).ok



def _rows_command(tmp_path: Path, rows) -> list:
    """一个打印行的命令：[当前 Python, rows.py]，在工程根下跑。"""
    (tmp_path / "rows.py").write_text(
        "import json, sys\n"
        f"sys.stdout.write(json.dumps({rows!r}))\n", encoding="utf-8")
    return [sys.executable, "rows.py"]


def test_command_data_source_goes_through_the_same_plan(tmp_path):
    """type: command 和 csv 走同一份计划：字段表认得 command，命令给的行照样渲染模板。"""
    conf = _minimal(tmp_path)
    conf["categories"]["ingredients"]["data_source"] = {
        "type": "command", "id_column": "enemy_id",
        "command": _rows_command(tmp_path, [{"enemy_id（资产名）": "E_A", "visual": "slime"},
                                            {"enemy_id（资产名）": "E_B", "visual": "bat"}])}
    cfg = _write(tmp_path, conf)
    report = check_config(cfg, tmp_path)
    assert report.ok, report.errors
    assert not any("不认识" in n for n in report.notes), report.notes

    conf["categories"]["ingredients"]["prompt_template"] = "Icon of {color}."
    report = check_config(_write(tmp_path, conf), tmp_path)
    assert not report.ok and "color" in _messages(report)


def test_command_failure_is_a_data_source_error(tmp_path):
    conf = _minimal(tmp_path)
    (tmp_path / "rows.py").write_text("import sys\nsys.exit('表不在')\n", encoding="utf-8")
    conf["categories"]["ingredients"]["data_source"] = {
        "type": "command", "id_column": "enemy_id", "command": [sys.executable, "rows.py"]}
    report = check_config(_write(tmp_path, conf), tmp_path)
    assert not report.ok
    msg = _messages(report)
    assert "ingredients" in msg and "数据源加载失败" in msg and "表不在" in msg

# -------------------- 模板 --------------------

def test_template_referencing_missing_field(tmp_path):
    """语法没问题，但字段在真实条目上不存在 —— 只查 YAML 语法查不出来。"""
    conf = _minimal(tmp_path)
    conf["categories"]["ingredients"]["prompt_template"] = "Icon of {nonexistent}."
    cfg = _write(tmp_path, conf)
    report = check_config(cfg, tmp_path)
    assert not report.ok
    msg = _messages(report)
    assert "nonexistent" in msg
    assert "visual" in msg          # 列出可用字段


def test_missing_prompt_template(tmp_path):
    conf = _minimal(tmp_path)
    del conf["categories"]["ingredients"]["prompt_template"]
    cfg = _write(tmp_path, conf)
    report = check_config(cfg, tmp_path)
    assert not report.ok
    assert "prompt_template" in _messages(report)


def test_derived_field_failure_reported(tmp_path):
    conf = _minimal(tmp_path)
    conf["categories"]["ingredients"]["derived_fields"] = {"x": "upper(nope)"}
    cfg = _write(tmp_path, conf)
    assert not check_config(cfg, tmp_path).ok


# -------------------- 路径与后端相容 --------------------

def test_game_prefix_with_filesystem_adapter(tmp_path):
    conf = _minimal(tmp_path)
    conf["output_root"] = "/Game/Art"
    cfg = _write(tmp_path, conf)
    report = check_config(cfg, tmp_path)
    assert not report.ok
    assert "/Game/" in _messages(report)


def test_model_with_image_gen_backend(tmp_path):
    """image-gen 用 chain 表达模型选择，不认 model —— 4.0.0 起这是**错**，不是提示。

    第一版在「错误 + 治理 + 提示」拼起来的字符串里找子串，任何严重度都能过：
    真降级成提示了它照样绿。外部评审点出来的。
    """
    conf = _minimal(tmp_path)
    conf["backend"] = "image-gen"
    conf["model"] = "gemini-3-pro-image"
    cfg = _write(tmp_path, conf)
    report = check_config(cfg, tmp_path)
    assert not report.ok
    hits = [e for e in report.errors if "不支持 model" in e and "chain" in e]
    assert len(hits) == 1, report.errors


def test_model_with_laozhang_backend_is_fine(tmp_path):
    conf = _minimal(tmp_path)
    conf["backend"] = "laozhang"
    conf["model"] = "gemini-3-pro-image"
    cfg = _write(tmp_path, conf)
    report = check_config(cfg, tmp_path)
    assert "不支持 model" not in _messages(report)


def test_image_and_reference_paths_conflict(tmp_path):
    """两个文件都真实存在，把「文件不存在」这条干扰排除掉。

    第一版这条测试是假绿：两个路径都不存在，「文件不存在」的报错里同样含
    image 和 reference_paths 字样，断言被它满足了 —— 把互斥检查整个删掉，
    测试照样通过。
    """
    (tmp_path / "art").mkdir()
    (tmp_path / "art" / "anchor.png").write_bytes(_PNG)
    (tmp_path / "art" / "base.png").write_bytes(_PNG)
    conf = _minimal(tmp_path)
    conf["style"] = {"reference_paths": ["anchor.png"]}
    conf["categories"]["ingredients"]["image"] = "base.png"
    cfg = _write(tmp_path, conf)
    report = check_config(cfg, tmp_path)
    assert not report.ok
    assert any("互斥" in e for e in report.errors)      # 断言这条检查本身


# -------------------- 未完成标记 --------------------

def test_todo_in_prompt_template_is_a_note_not_error(tmp_path):
    """创作性未定稿：能出图，只是风格还没满意 —— 不该拦住人。"""
    conf = _minimal(tmp_path)
    conf["categories"]["ingredients"]["prompt_template"] = "TODO: 描述画面 {visual}"
    cfg = _write(tmp_path, conf)
    report = check_config(cfg, tmp_path)
    assert report.ok                       # 不报错
    assert any("TODO" in n for n in report.notes)


def test_todo_in_style_is_a_note(tmp_path):
    conf = _minimal(tmp_path)
    conf["style"] = {"prompt_prefix": "TODO: 定全局风格"}
    cfg = _write(tmp_path, conf)
    report = check_config(cfg, tmp_path)
    assert report.ok
    assert any("TODO" in n for n in report.notes)


def test_empty_style_prefix_is_not_an_error(tmp_path):
    """风格可以写在 category 里，或用 skip_global_style —— 不强制非空。"""
    conf = _minimal(tmp_path)
    conf["style"] = {}
    cfg = _write(tmp_path, conf)
    assert check_config(cfg, tmp_path).ok


# -------------------- 配置本身 --------------------

def test_missing_config_file(tmp_path):
    report = check_config(tmp_path / "nope.yaml", tmp_path)
    assert not report.ok
    assert "nope.yaml" in _messages(report)


def test_no_categories(tmp_path):
    conf = _minimal(tmp_path)
    conf["categories"] = {}
    cfg = _write(tmp_path, conf)
    report = check_config(cfg, tmp_path)
    assert not report.ok
    assert "categories" in _messages(report)


def test_unknown_backend_name(tmp_path):
    conf = _minimal(tmp_path)
    conf["backend"] = "midjourney"
    cfg = _write(tmp_path, conf)
    report = check_config(cfg, tmp_path)
    assert not report.ok
    assert "midjourney" in _messages(report)


def test_global_reference_path_reported_once(tmp_path):
    """全局参考图缺失只该报一次，不该每个 category 报一遍。"""
    conf = _minimal(tmp_path)
    conf["style"] = {"reference_paths": ["missing-anchor.png"]}
    conf["categories"]["second"] = {
        "data_source": {"type": "json_dict", "path": "items.json"},
        "prompt_template": "Another {visual}.",
    }
    cfg = _write(tmp_path, conf)
    report = check_config(cfg, tmp_path)
    hits = [e for e in report.errors if "missing-anchor.png" in e]
    assert len(hits) == 1, f"报了 {len(hits)} 次：{hits}"


# -------------------- 模型能力与配置相容 --------------------

def test_openai_model_with_reference_paths_is_an_error(tmp_path):
    """gpt-image-* 走 OpenAI 路径，没有多图 reference —— 配了风格锚必然全军覆没。

    这是配置层就能静态判定的事，不该拖到烧钱的运行时才发现。
    """
    (tmp_path / "art").mkdir()
    (tmp_path / "art" / "anchor.png").write_bytes(_PNG)
    conf = _minimal(tmp_path)
    conf["backend"] = "laozhang"
    conf["model"] = "gpt-image-2.5-flare"
    conf["style"] = {"reference_paths": ["anchor.png"]}
    cfg = _write(tmp_path, conf)
    report = check_config(cfg, tmp_path)
    assert not report.ok
    msg = _messages(report)
    assert "gpt-image-2.5-flare" in msg
    assert "reference_paths" in msg
    assert "gemini" in msg          # 指出出路


def test_openai_model_at_category_level_also_checked(tmp_path):
    """category 级的 model 同样要查 —— 顶层配 gemini 不代表每个 category 都是。"""
    (tmp_path / "art").mkdir()
    (tmp_path / "art" / "anchor.png").write_bytes(_PNG)
    conf = _minimal(tmp_path)
    conf["backend"] = "laozhang"
    conf["model"] = "gemini-3-pro-image"
    conf["style"] = {"reference_paths": ["anchor.png"]}
    conf["categories"]["ingredients"]["model"] = "gpt-image-2.5-flare"
    cfg = _write(tmp_path, conf)
    assert not check_config(cfg, tmp_path).ok


def test_openai_model_without_reference_is_fine(tmp_path):
    """不配风格锚时 gpt-image-* 完全可用，别误报。"""
    conf = _minimal(tmp_path)
    conf["backend"] = "laozhang"
    conf["model"] = "gpt-image-2.5-flare"
    cfg = _write(tmp_path, conf)
    report = check_config(cfg, tmp_path)
    assert report.clean, _messages(report)


def test_openai_model_with_image_is_fine(tmp_path):
    """image（单张编辑底图）走的是 edits 端点，OpenAI 路径支持。"""
    (tmp_path / "art").mkdir()
    (tmp_path / "art" / "base.png").write_bytes(_PNG)
    conf = _minimal(tmp_path)
    conf["backend"] = "laozhang"
    conf["model"] = "gpt-image-2.5-flare"
    conf["categories"]["ingredients"]["image"] = "base.png"
    cfg = _write(tmp_path, conf)
    report = check_config(cfg, tmp_path)
    assert report.ok, report.errors


# -------------------- 决策来源 --------------------
# 「必须询问」档的字段要写明值从哪来。挡不住一个决心撒谎的 AI，但挡得住
# 「顺手填了忘了问」—— 而后者才是实际会发生的。

def _write_raw(tmp_path: Path, text: str) -> Path:
    (tmp_path / "items.json").write_text(
        json.dumps({"pearl": {"visual": "black pearls"}}), encoding="utf-8")
    p = tmp_path / "asset-config.yaml"
    p.write_text(text, encoding="utf-8")
    return p


_BASE = """$schema_version: 1
adapter: filesystem
output_root: art
categories:
  ingredients:
    data_source:
      type: json_dict
      path: items.json
    prompt_template: "Icon of {visual}."
"""


def test_must_ask_field_without_source_is_a_governance_issue(tmp_path):
    """缺来源注释**不影响这份配置能不能跑** —— 所以它不进 errors。

    格式化工具重排 YAML、删掉注释就会触发它，而运行语义完全没变。
    """
    cfg = _write_raw(tmp_path, _BASE + "backend: laozhang" + chr(10))
    report = check_config(cfg, tmp_path)
    assert report.ok                    # 运行合法性没问题
    assert not report.governance_ok     # 但没留下决策记录
    assert not report.clean
    msg = _messages(report)
    assert "backend" in msg
    assert "来源" in msg


def test_must_ask_field_with_source_passes(tmp_path):
    cfg = _write_raw(tmp_path, _BASE + """
# 来源：用户选定（候选 image-gen / laozhang）
backend: laozhang
""")
    report = check_config(cfg, tmp_path)
    assert report.ok, report.errors


def test_source_can_sit_in_a_multiline_comment_block(tmp_path):
    """来源那行不必紧贴字段，同一个注释块里就行。"""
    cfg = _write_raw(tmp_path, _BASE + """
# 生图后端。laozhang 随插件安装，需要 LAOZHANG_API_KEY
# 来源：用户选定
# （image-gen 那条要另外装，这个项目没装）
backend: laozhang
""")
    assert check_config(cfg, tmp_path).clean


def test_blank_line_breaks_the_comment_block(tmp_path):
    """隔了空行的注释是在说别的事，不能算这个字段的来源。"""
    cfg = _write_raw(tmp_path, _BASE + """
# 来源：用户选定

backend: laozhang
""")
    report = check_config(cfg, tmp_path)
    assert report.ok and not report.governance_ok


def test_category_level_field_also_needs_source(tmp_path):
    cfg = _write_raw(tmp_path, """$schema_version: 1
adapter: filesystem
output_root: art
categories:
  ingredients:
    aspect_ratio: "4:3"
    data_source:
      type: json_dict
      path: items.json
    prompt_template: "Icon of {visual}."
""")
    report = check_config(cfg, tmp_path)
    assert report.ok and not report.governance_ok
    assert "aspect_ratio" in _messages(report)


def test_id_column_needs_source_too(tmp_path):
    """复用既有决定也算来源 —— 要写的是「从哪来」，不是「问过谁」。"""
    (tmp_path / "f.csv").write_text("fid,v\na,x\n", encoding="utf-8")
    cfg = _write_raw(tmp_path, """$schema_version: 1
adapter: filesystem
output_root: art
categories:
  c:
    data_source:
      type: csv
      path: f.csv
      # 来源：沿用 docs/schema/xxx.yaml 的 identity_column
      id_column: fid
    prompt_template: "{v}"
""")
    assert check_config(cfg, tmp_path).clean


def test_absent_field_needs_no_source(tmp_path):
    """没写的字段用默认值，不需要注释。"""
    cfg = _write_raw(tmp_path, _BASE)
    assert check_config(cfg, tmp_path).clean


# -------------------- 与生成器共用同一份解析 --------------------

def _write_at(path: Path, conf: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(conf, sort_keys=False, allow_unicode=True),
                    encoding="utf-8")
    return path


def test_project_root_comes_from_config_not_config_dir(tmp_path):
    """**回归**：工程根按 config 的声明算，不是按 config 所在目录。

    以前校验器硬填 `config_path.parent`，生成器却走四级回退。config 放在
    子目录时，两者的相对路径基准不同 —— 校验通过的那份配置，跑起来读的是
    另一个位置的参考图，写的是另一个位置的输出目录。

    这里的参考图放在真正的工程根下；按旧口径会去 tools/art/ 找，报不存在。
    """
    (tmp_path / "art").mkdir()
    (tmp_path / "art" / "anchor.png").write_bytes(_PNG)
    (tmp_path / "tools").mkdir(exist_ok=True)
    (tmp_path / "tools" / "items.json").write_text(
        json.dumps({"pearl": {"visual": "black pearls"}}), encoding="utf-8")

    conf = {
        "adapter": "filesystem",
        "project_root": "..",
        "output_root": "art",
        "style": {"reference_paths": ["anchor.png"]},
        "categories": {
            "ing": {
                "data_source": {"type": "json_dict", "path": "tools/items.json"},
                "prompt_template": "Icon of {visual}.",
            }
        },
    }
    cfg = _write_at(tmp_path / "tools" / "asset-config.yaml", conf)

    report = check_config(cfg)          # 不传 project_root —— 让它自己按规则定
    assert report.ok, _messages(report)
    assert any(str(tmp_path.resolve()) in n for n in report.notes)


def test_explicit_project_root_still_overrides(tmp_path):
    """--project-root 仍然能覆盖本次校验，并且覆盖来源要说出来。"""
    cfg = _write(tmp_path, _minimal(tmp_path))
    other = tmp_path / "other"
    other.mkdir()
    (other / "items.json").write_text(
        json.dumps({"pearl": {"visual": "x"}}), encoding="utf-8")
    report = check_config(cfg, other)
    assert any("--project-root" in n for n in report.notes)


def test_every_item_is_rendered_not_just_the_first(tmp_path):
    """**回归**：以前只在第一个条目上试渲染，后面的模板问题要等真跑才暴露。"""
    cfg = _write(tmp_path, _minimal(tmp_path, categories={
        "ing": {
            "data_source": {"type": "json_dict", "path": "items.json"},
            "prompt_template": "Icon of {visual}.",
        }
    }))
    # _minimal 自己会写一份 items.json，所以这份要后写才不被盖掉
    (tmp_path / "items.json").write_text(
        json.dumps({"a": {"visual": "x"}, "b": {"other": "y"}}), encoding="utf-8")
    report = check_config(cfg, tmp_path)
    assert not report.ok
    assert "item='b'" in _messages(report)


def test_output_subdir_escape_is_caught(tmp_path):
    """越界的 output_subdir 会把图写到工程外面。校验以前完全不查这一项。"""
    cfg = _write(tmp_path, _minimal(tmp_path, categories={
        "ing": {
            "data_source": {"type": "json_dict", "path": "items.json"},
            "prompt_template": "Icon of {visual}.",
            "output_subdir": "../../escaped",
        }
    }))
    report = check_config(cfg, tmp_path)
    assert not report.ok
    assert "output_root 之外" in _messages(report)


def test_missing_global_reference_reported_once(tmp_path):
    """全局参考图进了每个 category 的计划 —— 不能有几个 category 就报几遍。"""
    cat = {
        "data_source": {"type": "json_dict", "path": "items.json"},
        "prompt_template": "Icon of {visual}.",
    }
    cfg = _write(tmp_path, _minimal(
        tmp_path,
        style={"reference_paths": ["missing.png"]},
        categories={"one": dict(cat), "two": dict(cat)},
    ))
    report = check_config(cfg, tmp_path)
    hits = [e for e in report.errors if "missing.png" in e]
    assert len(hits) == 1, report.errors


def test_unused_global_reference_still_checked(tmp_path):
    """所有 category 都 skip_global_style 时它不进任何计划，但路径写错仍值得说。"""
    cfg = _write(tmp_path, _minimal(
        tmp_path,
        style={"reference_paths": ["missing.png"]},
        categories={"one": {
            "data_source": {"type": "json_dict", "path": "items.json"},
            "prompt_template": "Icon of {visual}.",
            "skip_global_style": True,
        }},
    ))
    report = check_config(cfg, tmp_path)
    assert any("missing.png" in e for e in report.errors)


def test_item_level_model_capability_conflict_is_caught(tmp_path):
    """能力冲突问后端自己要 —— item 级的 model 以前也在检查范围外。"""
    (tmp_path / "art").mkdir(exist_ok=True)
    (tmp_path / "art" / "anchor.png").write_bytes(_PNG)
    cfg = _write(tmp_path, _minimal(
        tmp_path,
        backend="laozhang",
        style={"reference_paths": ["anchor.png"]},
        categories={"ing": {
            "data_source": {"type": "json_dict", "path": "items.json"},
            "prompt_template": "Icon of {visual}.",
        }},
    ))
    # _minimal 自己会写一份 items.json，所以这份要后写才不被盖掉
    (tmp_path / "items.json").write_text(
        json.dumps({"a": {"visual": "x", "model": "gpt-image-1"}}), encoding="utf-8")
    report = check_config(cfg, tmp_path)
    assert "OpenAI 路径" in _messages(report)


def test_main_does_not_hard_fill_project_root(tmp_path, monkeypatch, capsys):
    """**回归**：缺陷原本在 CLI 入口 —— 不给 --project-root 时它硬填 config 的父目录。

    走函数入口的测试看不到这条路径，所以这里跑真正的 main()。
    """
    import check_config as cc

    (tmp_path / "art").mkdir()
    (tmp_path / "art" / "anchor.png").write_bytes(_PNG)
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "items.json").write_text(
        json.dumps({"pearl": {"visual": "x"}}), encoding="utf-8")

    conf = {
        "adapter": "filesystem",
        "project_root": "..",
        "output_root": "art",
        "style": {"reference_paths": ["anchor.png"]},
        "categories": {"ing": {
            "data_source": {"type": "json_dict", "path": "tools/items.json"},
            "prompt_template": "Icon of {visual}.",
        }},
    }
    cfg = _write_at(tmp_path / "tools" / "asset-config.yaml", conf)

    assert cc.main(["--config", str(cfg)]) == 0
    assert str(tmp_path.resolve()) in capsys.readouterr().out


def test_main_finds_config_in_cwd(tmp_path, monkeypatch):
    """不给 --config 时按共享的默认位置找，和生成器同一套顺序。"""
    import check_config as cc

    cfg = _write(tmp_path, _minimal(tmp_path))
    assert cfg.name == "asset-config.yaml"
    monkeypatch.chdir(tmp_path)
    assert cc.main([]) == 0


# -------------------- 治理与运行合法性各走各的 --------------------

def test_governance_only_failure_exits_3(tmp_path, monkeypatch, capsys):
    """退码 3 让消费者机械地分辨「跑不了」和「没留决策记录」。"""
    import check_config as cc
    cfg = _write_raw(tmp_path, _BASE + "backend: laozhang" + chr(10))
    assert cc.main(["--config", str(cfg)]) == 3
    err = capsys.readouterr().err
    assert "[治理]" in err
    assert "配置本身能跑" in err


def test_runtime_error_still_exits_1_even_with_governance_issues(tmp_path, capsys):
    """运行合法性优先 —— 两样都坏时报 1，不报 3。"""
    import check_config as cc
    cfg = _write_raw(tmp_path, _BASE.replace(
        "path: items.json", "path: missing.json") + "backend: laozhang" + chr(10))
    assert cc.main(["--config", str(cfg)]) == 1
    err = capsys.readouterr().err
    assert "运行合法性" in err
    assert "另有 1 处治理问题" in err


def test_check_runtime_skips_governance(tmp_path, capsys):
    """下游只关心能不能跑时，不该被某个 agent 写配置的交互规矩拦住。"""
    import check_config as cc
    cfg = _write_raw(tmp_path, _BASE + "backend: laozhang" + chr(10))
    assert cc.main(["--config", str(cfg), "--check", "runtime"]) == 0
    assert "[治理]" not in capsys.readouterr().err


def test_check_governance_skips_runtime(tmp_path, capsys):
    """治理检查纯看原文注释 —— 数据源不在位也该能跑。"""
    import check_config as cc
    cfg = _write_raw(tmp_path, _BASE.replace(
        "path: items.json", "path: missing.json") + "backend: laozhang" + chr(10))
    assert cc.main(["--config", str(cfg), "--check", "governance"]) == 3
    err = capsys.readouterr().err
    assert "[治理]" in err
    assert "数据源" not in err          # 运行性检查根本没跑


def test_check_governance_on_a_valid_config_passes(tmp_path, capsys):
    import check_config as cc
    cfg = _write_raw(tmp_path, _BASE.replace("path: items.json", "path: missing.json"))
    assert cc.main(["--config", str(cfg), "--check", "governance"]) == 0
    assert "治理检查通过" in capsys.readouterr().out


def test_missing_file_is_a_runtime_error_in_every_mode(tmp_path):
    """治理档不能对着一个不存在的文件返回「干净」。"""
    missing = tmp_path / "nope.yaml"
    for mode in ("all", "runtime", "governance"):
        report = check_config(missing, tmp_path, checks=mode)
        assert not report.ok, mode


def test_unknown_check_mode_is_rejected(tmp_path):
    cfg = _write_raw(tmp_path, _BASE)
    with pytest.raises(ValueError, match="checks 只能是"):
        check_config(cfg, tmp_path, checks="nope")


def test_implicit_control_column_is_a_runtime_error(tmp_path, capsys):
    """4.0.0：表里有 model 列却没声明过 —— 行为依赖一个列名巧合，阻止。"""
    import check_config as cc
    # backend 要认 model，否则先撞上「后端不支持 model」那条运行性错误 ——
    # 这条测的是治理通道，不该被别的检查挡住
    cfg = _write(tmp_path, _minimal(tmp_path, backend="laozhang"))
    (tmp_path / "items.json").write_text(
        json.dumps({"pearl": {"visual": "x", "model": "业务数据"}}), encoding="utf-8")
    report = check_config(cfg, tmp_path)
    assert not report.ok
    assert "item_overrides" in _messages(report)
    args = ["--config", str(cfg), "--project-root", str(tmp_path)]
    assert cc.main(args) == 1
    # 两边开关必须配套，否则校验和执行又分家
    assert cc.main(args + ["--allow-implicit-overrides"]) == 0


def test_declaring_item_overrides_clears_it(tmp_path):
    cfg = _write(tmp_path, _minimal(tmp_path, categories={
        "ing": {
            "data_source": {"type": "json_dict", "path": "items.json"},
            "prompt_template": "Icon of {visual}.",
            "item_overrides": {},
        }
    }))
    (tmp_path / "items.json").write_text(
        json.dumps({"pearl": {"visual": "x", "model": "业务数据"}}), encoding="utf-8")
    assert check_config(cfg, tmp_path).clean


# -------------------- 降级：check 和生成器必须同一个判断 --------------------

def test_unsupported_field_is_a_runtime_error(tmp_path):
    """backend 不认 chain —— 丢掉它产出的不是要的那件事，所以是错，不是提示。"""
    cfg = _write(tmp_path, _minimal(tmp_path, backend="laozhang",
                                    style={"chain": "fancy"}))
    report = check_config(cfg, tmp_path)
    assert not report.ok
    assert "不支持 chain" in _messages(report)
    assert "--allow-degrade" in _messages(report)


def test_allow_degrade_makes_it_pass(tmp_path):
    cfg = _write(tmp_path, _minimal(tmp_path, backend="laozhang",
                                    style={"chain": "fancy"}))
    assert check_config(cfg, tmp_path, allow_degrade=True).ok


def test_check_cli_has_the_same_switch(tmp_path):
    """两边判断必须一致，否则校验和执行又会分家。"""
    import check_config as cc
    cfg = _write(tmp_path, _minimal(tmp_path, backend="laozhang",
                                    style={"chain": "fancy"}))
    args = ["--config", str(cfg), "--project-root", str(tmp_path)]
    assert cc.main(args) == 1
    assert cc.main(args + ["--allow-degrade"]) == 0


def test_top_level_model_check_is_not_duplicated(tmp_path):
    """顶层 model 不被后端支持这件事，计划层已经在查 —— 不该再报第二遍。"""
    cfg = _write(tmp_path, _minimal(tmp_path, model="gemini-3-pro-image"))
    report = check_config(cfg, tmp_path)
    hits = [e for e in report.errors if "不支持 model" in e]
    assert len(hits) == 1, report.errors


# -------------------- 来源检查只认有意义的位置 --------------------

_NESTED = """$schema_version: 1
adapter: filesystem
output_root: art
categories:
  ing:
    item_overrides:
      model: gen_model
      aspect_ratio: ar_col
    data_source:
      type: json_dict
      path: items.json
      columns:
        model: business_model
    extra_fields:
      model:
        pearl: x
    prompt_template: "Icon of {visual}."
"""


def test_nested_keys_do_not_need_a_source_comment(tmp_path):
    """**回归**：行首正则不看 YAML 层级，把 item_overrides 之下的 model 也当成
    「必须询问」档的字段 —— 而那正是本仓库自己文档里的示例写法。

    那几处的 model 是「哪一列覆盖生图模型」和「表头名」，不是一个待决策的值。
    """
    cfg = _write_raw(tmp_path, _NESTED)
    report = check_config(cfg, tmp_path)
    assert report.governance_ok, report.governance


def test_top_level_field_still_needs_a_source(tmp_path):
    cfg = _write_raw(tmp_path, _BASE + "backend: laozhang" + chr(10))
    assert not check_config(cfg, tmp_path).governance_ok


def test_style_chain_still_needs_a_source(tmp_path):
    cfg = _write_raw(tmp_path, _BASE + "style:" + chr(10) + "  chain: fancy" + chr(10))
    report = check_config(cfg, tmp_path)
    assert not report.governance_ok
    assert "chain" in _messages(report)


def test_category_field_still_needs_a_source(tmp_path):
    cfg = _write_raw(tmp_path, _BASE.replace(
        '    prompt_template: "Icon of {visual}."',
        '    aspect_ratio: "4:3"' + chr(10) + '    prompt_template: "Icon of {visual}."'))
    report = check_config(cfg, tmp_path)
    assert not report.governance_ok
    assert "aspect_ratio" in _messages(report)


def test_data_source_id_column_still_needs_a_source(tmp_path):
    (tmp_path / "f.csv").write_text("fid,v" + chr(10) + "a,x" + chr(10), encoding="utf-8")
    cfg = _write_raw(tmp_path, """$schema_version: 1
adapter: filesystem
output_root: art
categories:
  c:
    data_source:
      type: csv
      path: f.csv
      id_column: fid
    prompt_template: "{v}"
""")
    report = check_config(cfg, tmp_path)
    assert not report.governance_ok
    assert "id_column" in _messages(report)


def test_broken_yaml_in_governance_mode_is_a_runtime_error(tmp_path):
    p = tmp_path / "asset-config.yaml"
    p.write_text("a: [unclosed" + chr(10), encoding="utf-8")
    report = check_config(p, tmp_path, checks="governance")
    assert not report.ok


# -------------------- 全局参考图的存在性不能靠计划兜底 --------------------

def test_unusable_global_reference_is_caught_when_all_categories_skip(tmp_path):
    """**回归**：所有 category 都 skip_global_style 时，全局 refs 不进任何一份
    计划 —— 而 check 曾经假设「解析失败已由计划那边报过」，于是一条写错的
    全局路径从此查不出来。
    """
    cfg = _write(tmp_path, _minimal(
        tmp_path,
        style={"reference_paths": ["res://art/anchor.png"]},
        categories={"one": {
            "data_source": {"type": "json_dict", "path": "items.json"},
            "prompt_template": "Icon of {visual}.",
            "skip_global_style": True,
        }},
    ))
    report = check_config(cfg, tmp_path)
    assert not report.ok
    assert "style.reference_paths" in _messages(report)


# -------------------- 形状：check 和生成器同一份规则 --------------------

@pytest.mark.parametrize("cat_line", ["on:", "~:", "1:", "2024-01-01:"])
def test_non_string_category_name_fails_check(tmp_path, cat_line):
    """**回归**：以前 check 对这些全部退 0，而生成器按名指定就崩。"""
    cfg = _write_raw(tmp_path, _BASE.replace("  ingredients:", f"  {cat_line}"))
    report = check_config(cfg, tmp_path)
    assert not report.ok
    assert "加引号" in _messages(report)


def test_broken_style_and_broken_category_are_reported_together(tmp_path):
    """以前 check 报完 style 就 return，生成器只报 category —— 退码一样，
    但得修两轮才修得完。
    """
    cfg = _write_raw(tmp_path, _BASE.replace("output_root: art",
                                             "output_root: art\nstyle: oops")
                     .replace("  ingredients:", "  on:"))
    report = check_config(cfg, tmp_path)
    msgs = _messages(report)
    assert "style 应为映射" in msgs
    assert "加引号" in msgs


def test_res_prefix_in_data_source_is_a_note_in_check(tmp_path):
    """同一条告警，经共享计划到了 check 这边就是 note —— 两边说的是同一件事。"""
    cfg = _write_raw(tmp_path, _BASE.replace("path: items.json", 'path: "res://items.json"'))
    report = check_config(cfg, tmp_path)
    assert report.ok
    assert any("res://" in n and "5.0.0" in n for n in report.notes)



# -------------------- 冷启动测试暴露的问题（4.4.0） --------------------
# 一个没有上下文的 AI（codex）只读 SKILL.md 从零建配置时撞上的。

def test_todo_in_a_comment_above_the_template_is_noticed(tmp_path):
    """TODO 该写在注释里 —— 写进字符串会被发给生图模型。

    冷启动的 AI 正是这么做的，而校验器以前只扫字符串，看不见它。
    """
    cfg = _write_raw(tmp_path, _BASE.replace(
        '    prompt_template: "Icon of {visual}."',
        '    # TODO：构图还没定' + chr(10) + '    prompt_template: "Icon of {visual}."'))
    report = check_config(cfg, tmp_path)
    assert report.ok
    assert any("prompt_template" in n and "未定稿" in n for n in report.notes), report.notes


def test_todo_in_a_comment_above_style_prefix_is_noticed(tmp_path):
    cfg = _write_raw(tmp_path, _BASE.replace(
        "output_root: art",
        "output_root: art" + chr(10) + "style:" + chr(10)
        + "  # TODO：配色待定" + chr(10) + '  prompt_prefix: "Cute."'))
    report = check_config(cfg, tmp_path)
    assert any("prompt_prefix" in n and "未定稿" in n for n in report.notes), report.notes


def test_todo_comment_separated_by_blank_line_is_not_attached(tmp_path):
    """隔了空行的注释是在说别的事。"""
    cfg = _write_raw(tmp_path, _BASE.replace(
        '    prompt_template: "Icon of {visual}."',
        '    # TODO：别的事' + chr(10) + chr(10) + '    prompt_template: "Icon of {visual}."'))
    report = check_config(cfg, tmp_path)
    assert not any("未定稿" in n for n in report.notes), report.notes


def test_todo_inside_the_prompt_text_warns_it_will_be_sent(tmp_path):
    """写进字符串的 TODO 会原样发给生图模型 —— 要说的是这个，不只是「未定稿」。"""
    cfg = _write_raw(tmp_path, _BASE.replace(
        'prompt_template: "Icon of {visual}."',
        'prompt_template: "Icon of {visual}. TODO try side view"'))
    report = check_config(cfg, tmp_path)
    assert report.ok
    assert any("原样发给" in n for n in report.notes), report.notes


def test_placeholder_file_named_png_is_not_an_image(tmp_path):
    """「在」不等于「是一张图」—— 冷启动测试里 codex 自己发现了夹具里的假 PNG。"""
    (tmp_path / "art").mkdir(exist_ok=True)
    (tmp_path / "art" / "anchor.png").write_text("PNG-style-anchor", encoding="utf-8")
    cfg = _write(tmp_path, _minimal(tmp_path, style={"reference_paths": ["anchor.png"]}))
    report = check_config(cfg, tmp_path)
    assert not report.ok
    assert "不是认得出的图片" in _messages(report)


@pytest.mark.parametrize("head", [
    b"\x89PNG\r\n\x1a\n" + b"\x00" * 8,
    b"\xff\xd8\xff\xe0" + b"\x00" * 12,
    b"RIFF\x00\x00\x00\x00WEBPVP8 ",
    b"GIF89a" + b"\x00" * 10,
])
def test_real_image_headers_pass(tmp_path, head):
    (tmp_path / "art").mkdir(exist_ok=True)
    (tmp_path / "art" / "anchor.img").write_bytes(head)
    cfg = _write(tmp_path, _minimal(tmp_path, style={"reference_paths": ["anchor.img"]}))
    assert check_config(cfg, tmp_path).ok


def test_edit_base_image_is_also_checked(tmp_path):
    (tmp_path / "art").mkdir(exist_ok=True)
    (tmp_path / "art" / "base.png").write_text("not an image", encoding="utf-8")
    cfg = _write(tmp_path, _minimal(tmp_path, categories={"ing": {
        "data_source": {"type": "json_dict", "path": "items.json"},
        "prompt_template": "Icon of {visual}.",
        "image": "base.png",
    }}))
    assert "不是认得出的图片" in _messages(check_config(cfg, tmp_path))


def test_redundant_project_root_is_noted(tmp_path):
    """config 就在工程根还写 project_root: . —— 冷启动的 AI 写了一份和项目环境
    声明重复的。不算错，但多一份声明就多一处可能对不上。
    """
    (tmp_path / "Game.uproject").write_text("{}", encoding="utf-8")
    cfg = _write(tmp_path, _minimal(tmp_path, project_root="."))
    report = check_config(cfg)
    assert report.ok
    assert any("可以不写" in n for n in report.notes), report.notes


def test_project_root_that_changes_the_root_is_not_noted(tmp_path):
    """config 在子目录、靠 project_root 指回工程根 —— 这份声明是有用的。"""
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "items.json").write_text(
        json.dumps({"pearl": {"visual": "x"}}), encoding="utf-8")
    cfg = _write_at(tmp_path / "tools" / "asset-config.yaml", {
        "adapter": "filesystem", "project_root": "..", "output_root": "art",
        "categories": {"ing": {"data_source": {"type": "json_dict", "path": "tools/items.json"},
                               "prompt_template": "Icon of {visual}."}}})
    report = check_config(cfg)
    assert not any("可以不写" in n for n in report.notes), report.notes


def test_project_root_without_any_project_marker_is_not_noted(tmp_path):
    """探测不到工程时，写 project_root 是唯一能钉住根的办法。"""
    cfg = _write(tmp_path, _minimal(tmp_path, project_root="."))
    assert not any("可以不写" in n for n in check_config(cfg).notes)


# -------------------- 不认识的字段（冷启动评测第一次正式运行挖出来的） --------------------

def _cat(**extra):
    return {"ingredients": {
        "data_source": {"type": "json_dict", "path": "items.json"},
        "prompt_template": "Icon of {visual}.", **extra}}


def test_misspelled_category_field_is_an_error(tmp_path):
    """**回归**：`aspect_ration: "4:3"` 以前校验照样退 0，生成时静默用默认比例。"""
    cfg = _write(tmp_path, _minimal(tmp_path, categories=_cat(aspect_ration="4:3")))
    report = check_config(cfg, tmp_path)
    assert not report.ok
    assert "像是 'aspect_ratio' 拼错了" in _messages(report)


def test_misspelled_top_level_field_is_an_error(tmp_path):
    cfg = _write(tmp_path, _minimal(tmp_path, backnd="laozhang"))
    report = check_config(cfg, tmp_path)
    assert not report.ok
    assert "像是 'backend' 拼错了" in _messages(report)


def test_misspelled_data_source_field_is_an_error(tmp_path):
    cfg = _write(tmp_path, _minimal(tmp_path, categories={"ingredients": {
        "data_source": {"type": "json_dict", "path": "items.json", "filtr": {"a": 1}},
        "prompt_template": "Icon of {visual}."}}))
    assert "像是 'filter' 拼错了" in _messages(check_config(cfg, tmp_path))


def test_typo_detection_ignores_case(tmp_path):
    """用全大写：`Aspect_Ratio` 只差两个字母，大小写敏感地比相似度也有 0.83，
    照样越过阈值 —— 第一版用的就是它，变异验证发现它根本测不出大小写处理。
    """
    cfg = _write(tmp_path, _minimal(tmp_path, categories=_cat(ASPECT_RATIO="4:3")))
    assert "像是 'aspect_ratio' 拼错了" in _messages(check_config(cfg, tmp_path))


def test_real_field_at_the_wrong_level_is_an_error(tmp_path):
    """顶层的 aspect_ratio 不生效 —— 它只在 category 里起作用。看着像写对了，
    其实什么都没发生，是最难自己发现的那种。
    """
    cfg = _write(tmp_path, _minimal(tmp_path, aspect_ratio="16:9"))
    report = check_config(cfg, tmp_path)
    assert not report.ok
    msg = _messages(report)
    assert "写在顶层不生效" in msg and "category 里" in msg


def test_model_inside_style_is_an_error(tmp_path):
    """指引专门说过 model 放顶层不放 style —— 放进 style 就没人读了。"""
    cfg = _write(tmp_path, _minimal(tmp_path, style={"model": "gemini-3-pro-image"}))
    assert "写在style 段不生效" in _messages(check_config(cfg, tmp_path))


def test_entirely_foreign_field_is_only_a_note(tmp_path):
    """配置不只属于一个消费者。完全陌生的字段可能是别的工具的，不能挡死。"""
    cfg = _write(tmp_path, _minimal(tmp_path, quality="high",
                                    categories=_cat(owner="美术组")))
    report = check_config(cfg, tmp_path)
    assert report.ok, report.errors
    assert any("'quality'" in n and "不会用它" in n for n in report.notes)
    assert any("'owner'" in n for n in report.notes)


def test_schema_version_and_legacy_engine_are_known(tmp_path):
    cfg = _write(tmp_path, _minimal(tmp_path))          # _minimal 带 $schema_version
    assert not any("不认识" in n for n in check_config(cfg, tmp_path).notes)


def test_bundled_example_has_no_unknown_fields():
    """字段表是从代码里 grep 出来的。漏一个真字段，合法配置就会被判成拼错 ——
    插件自带的完整示例用了大部分字段，拿它守着这张表。
    """
    import yaml
    import asset_context
    ex = Path(__file__).resolve().parents[2] / "generate-assets" / "examples" / "milk-tea-defense.yaml"
    conf = yaml.safe_load(ex.read_text(encoding="utf-8"))
    errs, notes = asset_context.config_field_problems(conf)
    for name, spec in conf["categories"].items():
        for m, lvl in ((spec, "category"), (spec.get("data_source"), "data_source")):
            e, n = asset_context.field_problems(m, lvl, name)
            errs += e
            notes += n
    assert errs == [] and notes == [], errs + notes
