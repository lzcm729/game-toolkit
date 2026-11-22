import json
import sys
import subprocess
import time
import textwrap

import pytest

from test_collect_gap import feature, gap, make_report, rewrite


@pytest.fixture
def project(tmp_path):
    (tmp_path / "design").mkdir()
    (tmp_path / "design/数据.html").write_text("第一行\n字段\n", encoding="utf-8")
    (tmp_path / "design/第二章.md").write_text("# 2. 章节\n一行正文\n", encoding="utf-8")
    path = tmp_path / "gap-analysis.config.yaml"
    path.write_text(gap.yaml.safe_dump({
        "$schema_version": 1,
        "docs_root": "design",
        "requirement_keys": {"type": "command", "command": [sys.executable, "resolve.py"],
                             "inputs": ["resolve.py"]},
        "systems": [{"name": "系统甲", "scope": "全篇", "docs": ["数据.html"]}]
    }, allow_unicode=True), encoding="utf-8")
    return tmp_path


def provider(project, body):
    program = """\
import json, sys
from pathlib import Path
assert Path.cwd() == Path(__file__).resolve().parent
assert sys.stdin.read() == ""
request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
assert request["version"] == 1
assert Path(request["docs_root"]).is_dir()
"""
    path = project / "resolve.py"
    path.write_text(program + textwrap.dedent(body), encoding="utf-8")


def test_cli_migrates_truncated_baseline_via_verified_citation(project, capsys):
    provider(project, """
        rows = request["baseline"]
        migrations = {}
        if rows:
            assert rows == [{
                "key": rows[0]["key"], "file": "旧表.csv", "line": 5, "end_line": 5, "detail": "名称列"
            }]
            migrations["0"] = {"file": "数据.html", "line": 2}
        files = {"数据.html": {"identity": "content/path", "anchors": {"2": "owner/entry/name"}}}
        print(json.dumps({"version": 1, "files": files, "migrations": migrations}))
        """)
    base = project / "base"
    out = project / "now"
    base.mkdir()
    out.mkdir()
    old_report = make_report(base, statuses=[gap.STATUSES[0]] * 2)
    long_text = "自动保存角色成长与状态" * 9
    old_row = feature(long_text + "（旧表.csv 第5行 名称列）", key="retired#r5#7fd1a56c")
    old_row["requirement"] = old_row["requirement"][:80]
    rewrite(old_report, "需求（规格.md:1）", long_text + "（旧表.csv 第5行 名称列）")
    original_report = old_report.read_bytes()
    run = {"schema_version": 1, "systems": {"系统甲": {"rows": [old_row], "code_only_present": True}}}
    original_run = json.dumps(run, ensure_ascii=False).encode()
    (base / "RUN.json").write_bytes(original_run)
    current = make_report(out, statuses=[gap.STATUSES[0]] * 2)
    rewrite(current, "需求（规格.md:1）", long_text + "信息（design/数据.html:2）")
    rewrite(current, "需求（规格.md:2）", "其余要求（第二章.md:2）")
    assert gap.main([str(out), "--project-root", str(project), "--baseline", str(base),
                     "--write-summary", "--stamp-keys"]) == 0
    rows = gap.read_json(out / "RUN.json")["systems"]["系统甲"]["rows"]
    assert rows[0]["key"].startswith("content/path#owner/entry/name#")
    assert rows[1]["key"].startswith("第二章#2#")
    rendered = (out / "TRANSITIONS.md").read_text(encoding="utf-8")
    assert f"要求键迁移并改写（{old_row['key']} → {rows[0]['key']}）" in rendered
    assert "要求键迁移 1，待核 0" in capsys.readouterr().out
    assert old_report.read_bytes() == original_report
    assert (base / "RUN.json").read_bytes() == original_run
    assert rows[0]["key"] in current.read_text(encoding="utf-8")


def test_anchors_follow_line_shift_and_refuse_ambiguous_bare_filename(project):
    provider(project, """
        file = Path(request["docs_root"]) / "数据.html"
        line = file.read_text(encoding="utf-8").splitlines().index("字段") + 1
        print(json.dumps({"version": 1, "files": {
            "数据.html": {"identity": "data", "anchors": {str(line): "entry/field"}}
        }, "migrations": {}}))
        """)
    root = project / "design"
    spec = gap.load_config(project / "gap-analysis.config.yaml")["requirement_keys"]
    before = gap.Documents(root)
    gap.run_requirement_keys(spec, project, before)
    key = gap.mint_key("属性（数据.html:2）", before)
    (root / "数据.html").write_text("\n\n第一行\n字段\n", encoding="utf-8")
    after = gap.Documents(root)
    gap.run_requirement_keys(spec, project, after)
    assert key == gap.mint_key("属性（数据.html:4）", after)

    (root / "nested").mkdir()
    (root / "数据.html").rename(root / "nested/数据.html")
    (root / "other").mkdir()
    (root / "other/数据.html").write_text("另一个文件\n", encoding="utf-8")
    after = gap.Documents(root)
    after.key_files = {"nested/数据.html": {"identity": "data", "anchors": {"4": "entry/field"}}}
    assert gap.mint_key("属性（nested/数据.html:4）", after) == key
    assert gap.mint_key("属性（数据.html:4）", after).startswith("数据#L4#")


@pytest.mark.parametrize("body,error", [
    ('sys.stderr.write("reader failed"); sys.exit(9)', "退出码 9"),
    ('print("startup logging")', "输出或依赖无效"),
    ('print(\'{"version": 1, "version": 1}\')', "重复 JSON 键"),
    ('print(json.dumps({"version": 1, "files": {"数据.html": '
     '{"identity": "bad#key", "anchors": {"2": "a"}}}, "migrations": {}}))', "identity、anchors"),
    ('print(json.dumps({"version": 1, "files": {}, "migrations": {"0": {"reason": "too many"}}}))',
     "有效基线索引"),
])
def test_provider_failures_stop_plan(project, capsys, body, error):
    provider(project, body)
    assert gap.main(["--plan", "--project-root", str(project)]) == 1
    assert error in capsys.readouterr().err


def test_single_report_does_not_execute_provider(project):
    provider(project, "sys.exit(9)")
    report = make_report(project)
    assert gap.main(["--report", str(report), "--project-root", str(project)]) == 0


@pytest.mark.parametrize("count, expected", [(1, 5), (2, 3)])
def test_migration_requires_unique_candidates_and_preserves_baseline_key(count, expected, tmp_path):
    old = feature("状态保持（旧表.csv:2）", key="legacy#r2#11111111")
    row = feature("状态保持（新表.html:3）", key="data#feature#11111111")
    migrations = {0: {"prefix": "data#feature"}}
    current = [dict(row) for _ in range(count)]
    matches = gap.match_rows(current, [old], migrations=migrations)
    assert {item[2] for item in matches} == {expected}
    text, _ = gap.transitions_text({"系统": {"rows": current}}, {"系统": {"rows": [old]}},
                                   tmp_path, migrations={"系统": migrations})
    assert old["key"] == "legacy#r2#11111111"
    if count == 2:
        assert "待核 1" in text and "消失 0" in text and "缺少唯一可匹配的本轮行" in text


def test_migration_does_not_use_document_drift_when_field_differs():
    old = feature("状态保持（旧表.csv:2）", key="legacy#r2#11111111")
    row = feature("状态保持（新表.html:3）", key="legacy#another-field#11111111")
    assert [part[2] for part in gap.match_rows([row], [old], migrations={0: {"prefix": "legacy#field"}})] == [3, 3]


def test_current_native_exact_match_takes_precedence_over_migration():
    old = feature("状态保持（旧表.csv:2）", key="legacy#r2#11111111")
    row = feature("状态保持（新表.html:3）", key="legacy#field#11111111")
    matches = gap.match_rows([row], [old, dict(row)], migrations={0: {"prefix": "legacy#field"}})
    assert [part[2] for part in matches] == [1, 3]

def test_explicit_legacy_replay_keeps_old_key_without_provider(project):
    provider(project, "sys.exit(9)")
    make_report(project)
    assert gap.main([str(project), "--legacy", "--project-root", str(project)]) == 0


def test_provider_inputs_participate_in_incremental_plan(project, monkeypatch):
    provider(project, """
        print(json.dumps({"version": 1, "files": {}, "migrations": {}}))
        """)
    config = gap.load_config(project / "gap-analysis.config.yaml")
    docs = gap.Documents(project / "design")
    spec = config["requirement_keys"]
    gap.run_requirement_keys(spec, project, docs)
    system, = config["systems"]
    scan = {"code": [], "refs": []}
    inputs = gap.input_snapshot(system, docs, project, scan, [])
    inputs["code_dirty"] = False
    base = {"project_head": "head", "systems": {"系统甲": {"inputs": inputs}}}
    (project / "RUN.json").touch()

    def git_read(root, *args, **kwargs):
        if args == ("rev-parse", "--is-inside-work-tree"):
            return "true"
        if args == ("rev-parse", "HEAD"):
            return "head"
        return ""

    monkeypatch.setattr(gap, "git_output", git_read)
    monkeypatch.setattr(gap, "code_dirty", lambda *args: False)
    assert gap.make_plan(config, base, project, project, docs, [], [])["carry"] == ["系统甲"]
    provider(project, """
        # A changed reader can emit the same addresses for now.
        print(json.dumps({"version": 1, "files": {}, "migrations": {}}))
        """)
    gap.run_requirement_keys(spec, project, docs)
    plan = gap.make_plan(config, base, project, project, docs, [], [])
    assert plan["rerun"] == ["系统甲"]
    assert "要求键配置或锚点指纹与基线不同" in plan["reasons"]["系统甲"]

def test_range_reaches_provider_for_current_and_baseline(project):
    provider(project, """
        assert [(r["line"], r["end_line"]) for r in request["baseline"] if r["file"] == "旧表.csv"] == [(2, 4)]
        assert [(r["line"], r["end_line"]) for r in request["current"]] == [(2, 4)]
        print(json.dumps({"version": 1, "files": {
            "数据.html": {"identity": "data", "anchors": {"2": "entry/A", "4": "entry/B"}}
        }, "current": {"0": {"anchor": "group/field"}},
             "migrations": {"0": {"file": "数据.html", "line": 2, "end_line": 4, "anchor": "group/field"}}}))
        """)
    (project / "design/数据.html").write_text("一\n二\n三\n四\n", encoding="utf-8")
    base, now = project / "base", project / "now"
    base.mkdir()
    now.mkdir()
    report = make_report(base, statuses=[gap.STATUSES[0]] * 2)
    rewrite(report, "需求（规格.md:1）", "一处规则（旧表.csv 第2至4行 列名）")
    report = make_report(now, statuses=[gap.STATUSES[0]] * 2)
    rewrite(report, "需求（规格.md:1）", "一处规则（数据.html:2-4）")
    assert gap.main([str(now), "--baseline", str(base), "--project-root", str(project), "--write-summary"]) == 0
    rows = gap.read_json(now / "RUN.json")["systems"]["系统甲"]["rows"]
    assert rows[0]["key"].startswith("data#group/field#")
    assert rows[0]["stable_address"] is True
    assert "要求键迁移 1，待核 0" in (now / "TRANSITIONS.md").read_text(encoding="utf-8")


def test_explicit_pending_overrides_even_original_exact_pair(tmp_path):
    old = feature("状态保持（旧表.csv:2）", key="legacy#r2#11111111")
    result = {0: {"reason": "明确待核"}}
    matches = gap.match_rows([dict(old)], [old], migrations=result)
    assert [part[2] for part in matches] == [3, 3]
    text, _ = gap.transitions_text({"系统": {"rows": [old]}}, {"系统": {"rows": [old]}},
                                   tmp_path, migrations={"系统": result})
    assert "明确待核" in text and "待核 1" in text


@pytest.mark.parametrize("new_anchor", ["record/B/name", "record/A/quantity"])
def test_stable_addresses_do_not_drift_across_records_or_fields(new_anchor):
    old = {**feature(key="data#record/A/name#11111111"), "stable_address": True}
    row = {**feature(key=f"data#{new_anchor}#11111111"), "stable_address": True}
    assert [part[2] for part in gap.match_rows([row], [old])] == [3, 3]
    # Old physical keys still get the ordinary drift recovery.
    assert [part[2] for part in gap.match_rows([row], [feature(key="data#L2#11111111")])] == [4]


def test_ambiguous_current_line_fails_without_writing_outputs(project, capsys):
    provider(project, """
        print(json.dumps({"version": 1, "files": {"数据.html": {
            "identity": "data", "anchors": {}, "ambiguous": {"2": "两个字段在同一行"}
        }}, "migrations": {}}))
        """)
    here = project / "now"
    here.mkdir()
    report = make_report(here)
    rewrite(report, "规格.md:2", "数据.html:2")
    before = report.read_bytes()
    assert gap.main([str(here), "--project-root", str(project), "--write-summary", "--stamp-keys"]) == 1
    assert "两个字段在同一行" in capsys.readouterr().out
    assert list(here.iterdir()) == [report] and report.read_bytes() == before


@pytest.mark.parametrize("response,problem", [
    ('{"version":1,"files":{"数据.html":{"identity":"data","anchors":{"999":"key"}}},"migrations":{}}', "999"),
    ('{"version":1,"files":{"数据.html":{"identity":"\\ud800","anchors":{"2":"key"}}},"migrations":{}}', "UTF-8"),
    ('{"version":1,"files":{"数据.html":{"identity":"data","anchors":{"2":"key"},"ambiguous":{"99":"two"}}},"migrations":{}}', "99"),
])
def test_invalid_provider_addresses_do_not_publish(project, capsys, response, problem):
    provider(project, f"print({response!r})")
    here = project / "now"
    here.mkdir()
    report = make_report(here)
    before = report.read_bytes()
    out = project / "output"
    assert gap.main([str(here), "--out", str(out), "--project-root", str(project),
                     "--write-summary", "--stamp-keys"]) == 1
    assert problem in capsys.readouterr().out
    assert not out.exists() and report.read_bytes() == before


def test_all_artifacts_are_encoded_before_replacing_any(project, capsys, monkeypatch):
    provider(project, """
        print(json.dumps({"version": 1, "files": {}, "migrations": {}}))
        """)
    here = project / "now"
    here.mkdir()
    report = make_report(here)
    before = report.read_bytes()
    existing = here / "SUMMARY.md"
    existing.write_bytes(b"previous summary")
    # Serialization failure unrelated to the provider contract must also leave all output untouched.
    def bad_record(*args):
        return {"string": chr(0xd800)}

    monkeypatch.setattr(gap, "run_record", bad_record)
    assert gap.main([str(here), "--project-root", str(project), "--write-summary", "--stamp-keys"]) == 1
    assert existing.read_bytes() == b"previous summary" and report.read_bytes() == before
    assert not (here / "RUN.json").exists()
    assert "编码" in capsys.readouterr().err


@pytest.mark.parametrize("extension", [".cmd", ".BAT"])
def test_rejects_batch_executables_before_launching(project, capsys, extension):
    script = project / ("reader" + extension)
    script.write_text("@echo off\necho batch ran>started", encoding="utf-8")
    path = project / "gap-analysis.config.yaml"
    config = gap.yaml.safe_load(path.read_text(encoding="utf-8"))
    config["requirement_keys"]["command"] = [str(script), "%PATH%"]
    path.write_text(gap.yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
    assert gap.main(["--plan", "--project-root", str(project)]) == 1
    assert "批处理" in capsys.readouterr().err
    assert not (project / "started").exists()


def test_provider_stdout_and_stderr_have_limits(project, capsys, monkeypatch):
    provider(project, """
        sys.stdout.write(" " * 8192)
        sys.stderr.write(" " * 8192)
        print(json.dumps({"version": 1, "files": {}, "migrations": {}}))
        """)
    monkeypatch.setattr(gap, "COMMAND_OUTPUT_LIMIT", 2048, raising=False)
    assert gap.main(["--plan", "--project-root", str(project)]) == 1
    assert "输出超过" in capsys.readouterr().err


def test_timeout_returns_and_cleans_entire_command_tree(project, capsys, monkeypatch):
    provider(project, """
        import subprocess, time
        grandchild = "import time; from pathlib import Path; time.sleep(2); Path('leaked').touch()"
        child = f"import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', {grandchild!r}]); time.sleep(2)"
        subprocess.Popen([sys.executable, "-c", child])
        time.sleep(3)
        """)
    monkeypatch.setattr(gap, "COMMAND_TIMEOUT", .6, raising=False)
    # Also shorten the former subprocess.run implementation so this regression fails quickly on it.
    original = subprocess.run
    def short_run(*args, **kwargs):
        if kwargs.get("timeout") == 60:
            kwargs["timeout"] = .6
        return original(*args, **kwargs)
    monkeypatch.setattr(gap.subprocess, "run", short_run)
    start = time.monotonic()
    assert gap.main(["--plan", "--project-root", str(project)]) == 1
    elapsed = time.monotonic() - start
    assert elapsed < 1.7
    assert "超时" in capsys.readouterr().err
    time.sleep(max(0, 2.5 - elapsed))
    assert not (project / "leaked").exists()
